//! Single-turn, tool-free text inference. No proxy, redirects, DNS, retries, or tool execution.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{fmt, io, net::SocketAddr, time::Duration};
use ureq::{http::HeaderValue, Agent};

pub mod decision;
use decision::{Call, Decision, HostMessage};

pub const MAX_INPUT: usize = 128 * 1024;

// Serialize directly into a bounded buffer. In decision mode, quotes and control
// bytes in evidence can be escaped twice (receipt JSON inside request JSON).
struct BoundedBody(Vec<u8>);

impl io::Write for BoundedBody {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.len() > MAX_INPUT - self.0.len() {
            return Err(io::Error::other(CONTEXT_FULL));
        }
        self.0.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Message {
    pub role: String,
    pub content: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Turn<M = Message> {
    pub address: SocketAddr,
    pub model: String,
    pub messages: Vec<M>,
    pub capacity: usize,
    pub max_tokens: usize,
    #[serde(default)]
    pub api_key: String,
}

pub const CONTEXT_FULL: &str = "context_length_exceeded";
fn validate_target(turn: &Turn) -> Result<(), &'static str> {
    if !turn.address.ip().is_loopback() || turn.address.port() == 0 {
        return Err("Alamat model harus berupa alamat loopback dengan port.");
    }
    if turn.model.trim().is_empty()
        || turn.model.len() > 512
        || turn.model.chars().any(char::is_control)
    {
        return Err("ID model tidak valid.");
    }
    if !(256..=2_097_152).contains(&turn.capacity) || !(1..turn.capacity).contains(&turn.max_tokens)
    {
        return Err("Anggaran konteks tidak valid.");
    }
    Ok(())
}

/// Drop only whole old exchanges. UTF-8 bytes plus template reserve are a
/// conservative estimate, not a tokenizer or a replacement for server limits.
fn prepare(turn: &mut Turn) -> Result<usize, &'static str> {
    validate_target(turn)?;
    let messages = &mut turn.messages;
    let start = usize::from(messages.first().is_some_and(|m| m.role == "system"));
    let history = &messages[start..];
    if messages.len() > 256
        || history.len() % 2 != 1
        || history
            .iter()
            .enumerate()
            .any(|(i, m)| m.role != if i % 2 == 0 { "user" } else { "assistant" })
        || messages.iter().any(|m| m.content.trim().is_empty())
    {
        return Err("Urutan peran atau isi pesan tidak valid.");
    }
    let size = |m: &Message| m.content.len() + 16;
    let budget = turn.capacity.saturating_sub(turn.max_tokens + 64);
    let latest = history.len() - 1;
    let mut used = messages[..start].iter().map(size).sum::<usize>() + size(&history[latest]);
    if used > budget {
        return Err("Pesan terlalu panjang untuk konteks model. Ringkas pesan.");
    }
    let mut drop = latest;
    for pair in history[..latest].rchunks_exact(2) {
        let pair_size = size(&pair[0]) + size(&pair[1]);
        if used + pair_size > budget {
            break;
        }
        used += pair_size;
        drop -= 2;
    }
    messages.drain(start..start + drop);
    Ok(drop / 2)
}

#[derive(Debug, Serialize)]
pub struct Stats {
    pub usage_reported: bool,
    pub tokens: u64,
    pub prompt_tokens: u64,
    pub served_model: String,
    pub dropped_turns: usize,
}

#[derive(Debug, Serialize)]
pub struct Reply {
    pub content: String,
    pub tool_calls: Vec<Call>,
    pub stats: Stats,
}

#[derive(Debug)]
pub struct Failure {
    pub message: &'static str,
    // Even a rejected completion may have consumed metered tokens.
    pub stats: Option<Stats>,
}
impl From<&'static str> for Failure {
    fn from(message: &'static str) -> Self {
        Self {
            message,
            stats: None,
        }
    }
}
impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.message)
    }
}
impl std::error::Error for Failure {}

fn completed_content(data: &Value) -> Result<&str, &'static str> {
    if !data["error"].is_null() {
        return Err("Model mengembalikan kesalahan.");
    }
    let choices = data["choices"]
        .as_array()
        .filter(|c| c.len() == 1)
        .ok_or("Respons model tidak valid.")?;
    let choice = &choices[0];
    let msg = &choice["message"];
    if choice["finish_reason"] != "stop" || msg["role"] != "assistant" {
        return Err("Giliran teks tidak selesai atau peran jawaban salah.");
    }
    if !(msg["tool_calls"].is_null() || msg["tool_calls"].as_array().is_some_and(Vec::is_empty))
        || !msg["function_call"].is_null()
        || !msg["refusal"].is_null()
    {
        return Err("Model tidak memberikan jawaban teks biasa.");
    }
    msg["content"].as_str().ok_or("Tidak ada jawaban teks.")
}

fn text_only(data: &Value) -> Result<&str, &'static str> {
    let text = completed_content(data)?.trim();
    // Some chat templates prefix the final answer with a private think block.
    let text = match text.strip_prefix("<think>") {
        Some(rest) => rest
            .split_once("</think>")
            .ok_or("Penalaran belum selesai.")?
            .1
            .trim(),
        None => text,
    };
    if text.is_empty()
        || [
            "<think>",
            "</think>",
            "<tool>",
            "<tool_call>",
            "</tool_call>",
            "<function_call>",
            "<|channel|>analysis",
        ]
        .iter()
        .any(|tag| text.contains(tag))
    {
        return Err("Tidak ada jawaban akhir berupa teks biasa.");
    }
    if text.starts_with('{') {
        if let Ok(Value::Object(object)) = serde_json::from_str(text) {
            if ["tool", "tool_calls", "function_call"]
                .iter()
                .any(|key| object.contains_key(*key))
                || (object.contains_key("name") && object.contains_key("arguments"))
            {
                return Err("Model meminta alat pada giliran teks.");
            }
        }
    }
    Ok(text)
}

/// Private chats can start mid-exchange (the DB retains a bounded history),
/// or have consecutive user entries from checkpoints or interrupted turns.
/// Keep the newest request, then fit a contiguous suffix before joining roles.
fn prepare_direct(turn: &mut Turn) -> Result<usize, &'static str> {
    validate_target(turn)?;
    let msgs = &mut turn.messages;
    if msgs.len() > 256
        || !msgs.last().is_some_and(|m| m.role == "user")
        || msgs.iter().enumerate().any(|(i, m)| {
            m.content.trim().is_empty()
                || !(m.role == "user" || m.role == "assistant" || i == 0 && m.role == "system")
        })
    {
        return Err("Riwayat chat pribadi tidak valid.");
    }
    let start = usize::from(msgs[0].role == "system");
    let mut first = msgs.len() - 1;
    let size = |m: &Message| m.content.len() + 16;
    let pinned = msgs[..start].iter().map(size).sum::<usize>() + size(&msgs[first]);
    let mut left = turn
        .capacity
        .saturating_sub(turn.max_tokens + 64)
        .checked_sub(pinned)
        .ok_or(CONTEXT_FULL)?;
    while first > start && size(&msgs[first - 1]) <= left {
        first -= 1;
        left -= size(&msgs[first]);
    }
    while msgs[first].role == "assistant" {
        first += 1;
    }
    let dropped = msgs
        .drain(start..first)
        .filter(|m| m.role == "assistant")
        .count();
    msgs.dedup_by(|next, prev| {
        if next.role != prev.role {
            return false;
        }
        prev.content.push_str("\n\n");
        prev.content.push_str(&next.content);
        true
    });
    Ok(dropped)
}

pub fn infer_direct(mut turn: Turn) -> Result<Reply, Failure> {
    let dropped = prepare_direct(&mut turn)?;
    send(turn, None, dropped, None)
}

/// POST one non-streaming OpenAI-compatible `/v1/chat/completions` request.
/// The server runs the model; this library owns context, transport, and final
/// answer validation. Only errors after dispatch carry metering stats.
pub fn infer(mut turn: Turn) -> Result<Reply, Failure> {
    let dropped = prepare(&mut turn)?;
    send(turn, None, dropped, None)
}

pub fn decide(turn: Turn<HostMessage>, decision: Decision) -> Result<Reply, Failure> {
    let mut turn = Turn {
        address: turn.address,
        model: turn.model,
        messages: decision::fold(turn.messages)?,
        capacity: turn.capacity,
        max_tokens: turn.max_tokens,
        api_key: turn.api_key,
    };
    validate_target(&turn)?;
    let format = decision.prepare(&mut turn)?;
    send(turn, Some(decision), 0, Some(format))
}

fn send(
    turn: Turn,
    decision: Option<Decision>,
    dropped_turns: usize,
    response_format: Option<Value>,
) -> Result<Reply, Failure> {
    #[derive(Serialize)]
    struct Request<'a> {
        model: &'a str,
        messages: &'a [Message],
        stream: bool,
        max_tokens: usize,
        temperature: f32,
        chat_template_kwargs: Value,
        #[serde(skip_serializing_if = "Option::is_none")]
        response_format: Option<Value>,
    }
    let request = Request {
        model: &turn.model,
        messages: &turn.messages,
        stream: false,
        max_tokens: turn.max_tokens,
        temperature: 0.3,
        chat_template_kwargs: json!({"enable_thinking":false}),
        response_format,
    };
    let body = if decision.is_some() {
        let mut body = BoundedBody(Vec::new());
        serde_json::to_writer(&mut body, &request).map_err(|_| CONTEXT_FULL)?;
        body.0
    } else {
        serde_json::to_vec(&request).map_err(|_| "Permintaan tidak valid.")?
    };
    let agent: Agent = Agent::config_builder()
        .proxy(None)
        .max_redirects(0)
        .timeout_global(Some(Duration::from_secs(120)))
        .build()
        .into();
    let mut req = agent
        .post(format!("http://{}/v1/chat/completions", turn.address))
        .header("Accept", "application/json")
        .header("Content-Type", "application/json");
    if !turn.api_key.is_empty() {
        let mut header = HeaderValue::from_str(&format!("Bearer {}", turn.api_key))
            .map_err(|_| "Kunci API tidak valid.")?;
        header.set_sensitive(true);
        req = req.header("Authorization", header);
    }
    let dispatched = |message| Failure {
        message,
        stats: Some(Stats {
            usage_reported: false,
            tokens: 0,
            prompt_tokens: 0,
            served_model: String::new(),
            dropped_turns,
        }),
    };
    let mut response = req.send(body.as_slice()).map_err(|e| {
        dispatched(match e {
            ureq::Error::StatusCode(401 | 403) => "Akses ditolak oleh model lokal.",
            ureq::Error::StatusCode(_) => "Model lokal menolak permintaan.",
            _ => "Model lokal tidak terjangkau atau koneksi terputus.",
        })
    })?;
    if !response.status().is_success() {
        return Err(dispatched("Respons model lokal gagal."));
    }
    if response
        .headers()
        .get("Content-Type")
        .and_then(|v| v.to_str().ok())
        .is_some_and(|v| v.starts_with("text/event-stream"))
    {
        return Err(dispatched(
            "Model mengirim stream; jawaban JSON lengkap diperlukan.",
        ));
    }
    let bytes = response
        .body_mut()
        .with_config()
        .limit(256 * 1024)
        .read_to_vec()
        .map_err(|_| dispatched("Respons model terlalu besar atau terputus."))?;
    let data: Value = serde_json::from_slice(&bytes)
        .map_err(|_| dispatched("Respons JSON model tidak valid."))?;
    let usage = &data["usage"];
    let count = |v: &Value| v.as_u64().filter(|n| *n <= i64::MAX as u64);
    let output = count(&usage["completion_tokens"]);
    let input = count(&usage["prompt_tokens"]);
    let stats = Stats {
        usage_reported: output.is_some() && input.is_some(),
        tokens: output.unwrap_or(0),
        prompt_tokens: input.unwrap_or(0),
        served_model: data["model"].as_str().unwrap_or("").to_owned(),
        dropped_turns,
    };
    let answer = match output {
        _ if (!usage["completion_tokens"].is_null() && output.is_none())
            || (!usage["prompt_tokens"].is_null() && input.is_none()) =>
        {
            Err("Laporan token model tidak valid.")
        }
        Some(0) => Err("Model tidak menghasilkan token jawaban."),
        Some(n) if n > turn.max_tokens as u64 => Err("Model melampaui batas token keluaran."),
        _ if input
            .is_some_and(|n| n.saturating_add(output.unwrap_or(0)) > turn.capacity as u64) =>
        {
            Err("Model melampaui batas konteks.")
        }
        _ => match &decision {
            Some(d) => completed_content(&data).and_then(|text| d.parse(text)),
            None => text_only(&data).map(|text| (text.to_owned(), Vec::new())),
        },
    };
    match answer {
        Ok((content, tool_calls)) => Ok(Reply {
            content,
            tool_calls,
            stats,
        }),
        Err(message) => Err(Failure {
            message,
            stats: Some(stats),
        }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn budget_keeps_system_latest_and_newest_complete_exchange() {
        let mut turn: Turn = serde_json::from_value(json!({
            "address":"[::1]:8000", "model":"tiny", "max_tokens":32, "capacity":256,
            "messages":[{"role":"system","content":"act"}, {"role":"user","content":"語".repeat(200)},
                {"role":"assistant","content":"old"}, {"role":"user","content":"small"},
                {"role":"assistant","content":"reply"}, {"role":"user","content":"latest"}]
        })).unwrap();
        assert_eq!(prepare(&mut turn).unwrap(), 1);
        let kept: Vec<_> = turn.messages.iter().map(|m| m.content.as_str()).collect();
        assert_eq!(kept, ["act", "small", "reply", "latest"]);
    }

    #[test]
    fn requires_one_finished_assistant_answer() {
        let mut data = json!({"choices":[{"message":{"role":"assistant","content":"<think>private</think> hi"},"finish_reason":"stop"}]});
        assert_eq!(text_only(&data), Ok("hi"));
        for content in [
            "<think>partial",
            "<think>private</think>",
            "leak</think>",
            "<tool_call>{}</tool_call>",
            "{\"tool\":\"read_file\"}",
            "",
        ] {
            data["choices"][0]["message"]["content"] = json!(content);
            assert!(text_only(&data).is_err());
        }
        data["choices"][0]["message"]["content"] = json!("answer");
        for reason in [
            Value::Null,
            json!("tool_calls"),
            json!("length"),
            json!("content_filter"),
        ] {
            data["choices"][0]["finish_reason"] = reason;
            assert!(text_only(&data).is_err());
        }
        data["choices"][0]["finish_reason"] = json!("stop");
        data["choices"][0]["message"]["role"] = json!("user");
        assert!(text_only(&data).is_err());
    }
}

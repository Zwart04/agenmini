//! ACP v1: https://agentclientprotocol.com/protocol/v1/transports
use serde_json::{json, Value};
use std::io::{BufRead, Read, Write};

pub type Result<T, E = &'static str> = std::result::Result<T, E>;
pub const AUTH: &str = "Autentikasi agy diperlukan; gunakan agy acp --login pada profil pekerja atau siapkan API key admin.";
const INVALID: &str = "Pesan ACP tidak valid.";
const FRAME: usize = 512 * 1024;
const ANSWER: usize = 256 * 1024;

struct Rpc<R, W> {
    reader: R,
    writer: W,
    remaining: usize,
    messages: usize,
    buffer: Vec<u8>,
    answer: String,
    session: Option<String>,
    seq: u32,
}

impl<R: BufRead, W: Write> Rpc<R, W> {
    fn send(&mut self, msg: &Value) -> Result<()> {
        serde_json::to_writer(&mut self.writer, msg).map_err(|_| "Gagal mengirim ke agy.")?;
        self.writer
            .write_all(b"\n")
            .and_then(|_| self.writer.flush())
            .map_err(|_| "Pipa agy ditutup.")
    }

    fn next(&mut self) -> Result<Value> {
        self.buffer.clear();
        let cap = self.remaining.min(FRAME);
        let n = (&mut self.reader)
            .take(cap as u64 + 1)
            .read_until(b'\n', &mut self.buffer)
            .map_err(|_| "Gagal membaca dari agy.")?;
        if n == 0 {
            return Err("agy menutup koneksi sebelum menjawab.");
        }
        if n > cap || self.messages == 0 {
            return Err("Keluaran ACP melebihi batas.");
        }
        self.messages -= 1;
        self.remaining -= n;
        if !self.buffer.ends_with(b"\n") {
            return Err(INVALID);
        }
        serde_json::from_slice(&self.buffer).map_err(|_| INVALID)
    }

    fn call(&mut self, method: &str, params: Value) -> Result<Value> {
        self.seq += 1;
        self.send(&json!({"jsonrpc":"2.0", "id":self.seq, "method":method, "params":params}))?;
        loop {
            let mut msg = self.next()?;
            if msg["jsonrpc"] != "2.0" {
                return Err(INVALID);
            }
            if let Some(m) = msg.get("method") {
                let m = m.as_str().ok_or(INVALID)?;
                if msg.get("result").is_some() || msg.get("error").is_some() {
                    return Err(INVALID);
                }
                if let Some(id) = msg.get("id") {
                    if !id.is_string() && !id.is_i64() && !id.is_u64() {
                        return Err(INVALID);
                    }
                    if m == "session/request_permission" {
                        // No remembered choices and no permission ever granted. Missing reject option: cancel.
                        let reject = msg["params"]["options"].as_array().and_then(|opts| {
                            let id = opts.iter().find(|o| o["kind"] == "reject_once")?["optionId"]
                                .as_str()?;
                            let scoped = method == "session/prompt"
                                && msg["params"]["sessionId"].as_str() == self.session.as_deref();
                            (scoped
                                && !id.is_empty()
                                && opts.iter().filter(|o| o["optionId"] == id).count() == 1)
                                .then_some(id)
                        });
                        let outcome = match reject {
                            Some(id) => json!({"outcome":"selected", "optionId":id}),
                            None => json!({"outcome":"cancelled"}),
                        };
                        self.send(
                            &json!({"jsonrpc":"2.0", "id":id, "result":{"outcome":outcome}}),
                        )?;
                    } else {
                        self.send(&json!({"jsonrpc":"2.0", "id":id, "error":{"code":-32601,"message":"Method not supported"}}))?;
                    }
                } else if m == "session/update" && method == "session/prompt" {
                    let p = &msg["params"];
                    if p["sessionId"].as_str() != self.session.as_deref() {
                        return Err("ID sesi ACP tidak cocok.");
                    }
                    let u = &p["update"];
                    if u["sessionUpdate"] == "agent_message_chunk" && u["content"]["type"] == "text"
                    {
                        let chunk = u["content"]["text"].as_str().ok_or(INVALID)?;
                        if self.answer.len() + chunk.len() > ANSWER {
                            return Err("Jawaban ACP terlalu panjang.");
                        }
                        self.answer.push_str(chunk);
                    }
                }
                continue;
            }
            if msg["id"].as_u64() != Some(u64::from(self.seq)) {
                return Err(INVALID);
            }
            if let Some(e) = msg.get("error") {
                if msg.get("result").is_some() {
                    return Err(INVALID);
                }
                return Err(
                    if e["code"].as_i64() == Some(-32000) || method == "authenticate" {
                        AUTH
                    } else {
                        "Permintaan ditolak agy. Periksa profil, kuota, dan versi ACP."
                    },
                );
            }
            return msg
                .get_mut("result")
                .filter(|r| r.is_object())
                .map(Value::take)
                .ok_or(INVALID);
        }
    }
}

pub fn turn(
    reader: impl BufRead,
    writer: impl Write,
    cwd: &str,
    prompt: &str,
    key: Option<&str>,
) -> Result<String> {
    let mut rpc = Rpc {
        reader,
        writer,
        remaining: 4 * 1024 * 1024,
        messages: 8192,
        buffer: Vec::new(),
        answer: String::new(),
        session: None,
        seq: 0,
    };
    let init = rpc.call("initialize", json!({"protocolVersion":1,"clientCapabilities":{},"clientInfo":{"name":"agenmini-acp","version":env!("CARGO_PKG_VERSION")}}))?;
    if init["protocolVersion"].as_u64() != Some(1) {
        return Err("Versi ACP tidak didukung; perlu v1.");
    }
    if key.is_some() {
        let offered = init["authMethods"].as_array().is_some_and(|methods| {
            methods.iter().any(|m| {
                m["id"] == "gemini-api-key" && (m.get("type").is_none() || m["type"] == "agent")
            })
        });
        if !offered {
            return Err("agy tidak menawarkan autentikasi gemini-api-key.");
        }
        rpc.call("authenticate", json!({"methodId":"gemini-api-key"}))?;
    }
    let session = rpc.call("session/new", json!({"cwd":cwd,"mcpServers":[]}))?;
    let sid = session["sessionId"]
        .as_str()
        .filter(|s| !s.is_empty() && s.len() <= 4096)
        .ok_or(INVALID)?;
    rpc.session = Some(sid.to_owned());
    let done = rpc.call(
        "session/prompt",
        json!({"sessionId":sid,"prompt":[{"type":"text","text":prompt}]}),
    )?;
    if done["stopReason"] != "end_turn" {
        return Err("Giliran ACP tidak selesai.");
    }
    if rpc.answer.trim().is_empty() {
        return Err("agy tidak menghasilkan jawaban teks.");
    }
    // Answer may be stored in chat history. Do not persist a literal configured key.
    if let Some(key) = key {
        if rpc.answer.contains(key) {
            rpc.answer = rpc.answer.replace(key, "*");
        }
    }
    Ok(rpc.answer)
}

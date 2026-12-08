//! https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion
use serde::{de::DeserializeOwned, Deserialize, Serialize};
use std::time::Duration;
use ureq::{http::HeaderValue, Agent};
use zeroize::Zeroizing;

use crate::Result;

const EXCHANGE: &str = "https://openrouter.ai/api/v1/auth/keys";
const CHAT: &str = "https://openrouter.ai/api/v1/chat/completions";

pub(crate) fn client() -> Agent {
    Agent::config_builder()
        .max_redirects(0)
        .https_only(true)
        .proxy(None)
        .timeout_global(Some(Duration::from_secs(90)))
        .build()
        .into()
}

fn post<T: DeserializeOwned>(
    agent: &Agent,
    endpoint: &str,
    body: &impl Serialize,
    key: Option<&str>,
    limit: u64,
) -> Result<T> {
    let mut request = agent
        .post(endpoint)
        .header("Accept", "application/json")
        .header("Content-Type", "application/json");
    if let Some(key) = key {
        let value = Zeroizing::new(format!("Bearer {key}"));
        let mut header =
            HeaderValue::from_str(&value).map_err(|_| "Malformed OpenRouter API key.")?;
        header.set_sensitive(true);
        request = request.header("Authorization", header);
    }
    let bytes = Zeroizing::new(serde_json::to_vec(body).map_err(|_| "Cannot encode request.")?);
    let mut response = request.send(bytes.as_slice()).map_err(|e| match e {
        ureq::Error::StatusCode(400 | 403) if endpoint == EXCHANGE => {
            "Authorization code invalid, denied, or expired. Restart login."
        }
        ureq::Error::StatusCode(401 | 403) => {
            "Access denied. Check model permissions or restart login."
        }
        ureq::Error::StatusCode(402) => "OpenRouter credit or key limit reached.",
        ureq::Error::StatusCode(429) => "OpenRouter rate limit reached. Try again later.",
        ureq::Error::StatusCode(400 | 404) => "OpenRouter rejected the model or request.",
        ureq::Error::StatusCode(_) => "OpenRouter request failed; no automatic retry.",
        _ => "Cannot reach OpenRouter securely; check network and retry manually.",
    })?;
    if !response.status().is_success() {
        return Err("Unexpected OpenRouter response status.");
    }
    let bytes = Zeroizing::new(
        response
            .body_mut()
            .with_config()
            .limit(limit)
            .read_to_vec()
            .map_err(|_| "OpenRouter response truncated, too large, or unreadable.")?,
    );
    serde_json::from_slice(&bytes).map_err(|_| "Invalid OpenRouter JSON response.")
}

pub(crate) fn exchange(agent: &Agent, code: &str, verifier: &str) -> Result<Zeroizing<String>> {
    #[derive(Serialize)]
    struct Grant<'a> {
        code: &'a str,
        code_verifier: &'a str,
        code_challenge_method: &'static str,
    }
    #[derive(Deserialize)]
    struct Key {
        key: String,
    }
    let reply: Key = post(
        agent,
        EXCHANGE,
        &Grant {
            code,
            code_verifier: verifier,
            code_challenge_method: "S256",
        },
        None,
        16 * 1024,
    )?;
    let key = Zeroizing::new(reply.key);
    if key.is_empty() || !key.bytes().all(|c| c.is_ascii_graphic()) {
        return Err("Malformed OpenRouter API key.");
    }
    Ok(key)
}

#[derive(Serialize)]
pub(crate) struct Message {
    pub(crate) role: &'static str,
    pub(crate) content: String,
}

#[derive(Deserialize)]
struct Response {
    choices: Vec<Choice>,
}
#[derive(Deserialize)]
struct Choice {
    message: Answer,
}
#[derive(Deserialize)]
struct Answer {
    content: String,
}

pub(crate) fn complete(
    agent: &Agent,
    key: &str,
    model: &str,
    messages: &[Message],
) -> Result<String> {
    #[derive(Serialize)]
    struct Chat<'a> {
        model: &'a str,
        messages: &'a [Message],
        max_tokens: u32,
        stream: bool,
    }
    let reply: Response = post(
        agent,
        CHAT,
        &Chat {
            model,
            messages,
            max_tokens: 1024,
            stream: false,
        },
        Some(key),
        512 * 1024,
    )?;
    reply
        .choices
        .into_iter()
        .next()
        .map(|c| c.message.content)
        .filter(|s| !s.trim().is_empty())
        .ok_or("OpenRouter returned no text answer.")
}

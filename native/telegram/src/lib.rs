//! Bounded Telegram Bot API transport.
//!
//! The bot token arrives only through the private stdin handshake, never argv.
//! The endpoint is fixed to https://api.telegram.org, redirects are refused, and
//! a mutation is attempted once: an ambiguous transport error is never replayed
//! into a duplicate send. Only a provider-declared 429 (or a read-only call) may
//! be retried. Transfer sizes, attempts and total retry time are bounded.
//! The worker intentionally installs no HTTP logger: ureq TRACE includes URI paths.
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use serde::Deserialize;
use serde_json::{json, value::RawValue, Value};
use std::borrow::Cow;
use std::hash::{BuildHasher, RandomState};
use std::time::{Duration, Instant};
use ureq::{http::Response, Agent, Body};

pub const DEFAULT_BASE: &str = "https://api.telegram.org";
/// Allow some framing headroom so modestly oversized uploads get an ID-correlated refusal.
pub const MAX_LINE: usize = 32 * 1024 * 1024;
/// A JSON request body for a JSON method.
pub const MAX_REQUEST: usize = 256 * 1024;
/// A Telegram JSON answer.
const MAX_RESPONSE: usize = 256 * 1024;
const MAX_UPLOAD: usize = 20 * 1024 * 1024;
const MAX_PHOTO: usize = 10 * 1024 * 1024;
const MAX_DOWNLOAD: usize = 20 * 1024 * 1024;
const MAX_CAPTION: usize = 1024;
const MAX_ATTEMPTS: u32 = 3;
const RETRY_CAP_SECS: u64 = 30;
const SHORT: Duration = Duration::from_secs(70);
const POLL: Duration = Duration::from_secs(75);
const TRANSFER: Duration = Duration::from_secs(240);

pub const HELP: &str = r#"agenmini-telegram: Telegram Bot API transport for Agen Mini.
Reads one JSON handshake line {"token":"<bot token>"} from stdin,
then newline-delimited requests {"id":N,"method":"...","params":{...}} and answers
{"id":N,"ok":true,"result":...} or {"id":N,"ok":false,"description":"..."}.
Methods: getMe, getUpdates, setMyCommands, sendMessage, editMessageText,
editMessageReplyMarkup, deleteMessage, sendChatAction, answerCallbackQuery,
getFile, upload, download. The token never appears in argv. The endpoint is fixed
to https://api.telegram.org."#;

/// A refusal from Telegram or its transport. The token and full URL are never
/// carried in the message.
#[derive(Debug)]
pub struct ApiError {
    pub message: String,
    pub code: Option<i64>,
    /// No definitive Bot API outcome; a host must not replay a mutation.
    pub transport: bool,
    retry_after: Option<u64>,
}

impl ApiError {
    fn text(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
            code: None,
            retry_after: None,
            transport: false,
        }
    }
    fn transport() -> Self {
        Self {
            message: "Hasil permintaan Telegram tidak dapat dipastikan.".into(),
            code: None,
            retry_after: None,
            transport: true,
        }
    }
}

impl std::fmt::Display for ApiError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}
impl std::error::Error for ApiError {}
impl From<&'static str> for ApiError {
    fn from(message: &'static str) -> Self {
        ApiError::text(message)
    }
}

fn simple_method(method: &str) -> bool {
    matches!(
        method,
        "getMe"
            | "getUpdates"
            | "setMyCommands"
            | "sendMessage"
            | "editMessageText"
            | "editMessageReplyMarkup"
            | "deleteMessage"
            | "sendChatAction"
            | "answerCallbackQuery"
            | "getFile"
    )
}

/// Mutation methods are attempted once; a lost answer must not become a resend.
fn read_only(method: &str) -> bool {
    matches!(method, "getMe" | "getUpdates" | "getFile")
}

/// `<digits>:<opaque>` with a charset safe to place in a path segment.
pub fn token_shape(token: &str) -> bool {
    if !(10..=200).contains(&token.len()) {
        return false;
    }
    let (head, tail) = match token.split_once(':') {
        Some(parts) => parts,
        None => return false,
    };
    !head.is_empty()
        && head.len() <= 20
        && head.bytes().all(|b| b.is_ascii_digit())
        && !tail.is_empty()
        && tail.len() <= 128
        && tail
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

/// A relative Telegram file path used to build the fixed download URL.
pub fn safe_file_path(path: &str) -> bool {
    !path.is_empty()
        && path.len() <= 255
        && !path.contains("..")
        && path.split('/').all(|part| !matches!(part, "" | "." | ".."))
        && path
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'/' | b'_' | b'.' | b'-'))
}

fn safe_filename(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .filter(|c| !c.is_control() && !matches!(c, '"' | '\\' | '/'))
        .take(200)
        .collect();
    let trimmed = cleaned.trim();
    if trimmed.is_empty() {
        "file".to_string()
    } else {
        trimmed.to_string()
    }
}

fn answer(method: &str, mut response: Response<Body>) -> Result<Value, ApiError> {
    #[derive(Deserialize)]
    struct Envelope {
        ok: bool,
        result: Option<Value>,
        error_code: Option<i64>,
        description: Option<String>,
        parameters: Option<Parameters>,
    }
    #[derive(Deserialize)]
    struct Parameters {
        retry_after: Option<u64>,
    }

    let status = response.status();
    if status.as_u16() == 408 || (status.as_u16() != 200 && !status.is_client_error()) {
        return Err(ApiError::transport());
    }
    let bytes = response
        .body_mut()
        .with_config()
        .limit(MAX_RESPONSE as u64)
        .read_to_vec()
        .map_err(|_| ApiError::transport())?;
    let envelope: Envelope = serde_json::from_slice(&bytes).map_err(|_| ApiError::transport())?;
    if status.as_u16() == 200 && envelope.ok && envelope.error_code.is_none() {
        return envelope
            .result
            .filter(|result| match method {
                "getUpdates" => result.is_array(),
                "setMyCommands" | "sendChatAction" | "answerCallbackQuery" | "deleteMessage" => {
                    result.as_bool() == Some(true)
                }
                "editMessageText" | "editMessageReplyMarkup" if result.as_bool() == Some(true) => {
                    true
                }
                "sendMessage"
                | "editMessageText"
                | "editMessageReplyMarkup"
                | "sendPhoto"
                | "sendDocument" => result.get("message_id").and_then(Value::as_u64).is_some(),
                _ => result.is_object(),
            })
            .ok_or_else(ApiError::transport);
    }
    let code = i64::from(status.as_u16());
    let Some(description) = envelope.description.filter(|s| !s.is_empty()) else {
        return Err(ApiError::transport());
    };
    if !status.is_client_error()
        || envelope.ok
        || envelope.result.is_some()
        || envelope.error_code != Some(code)
    {
        return Err(ApiError::transport());
    }
    // Never echo provider text: it may quote the secret URL, token or request body.
    let message = match code {
        409 => "Conflict: pembaruan Telegram sedang dipakai.",
        400 if description.contains("message is not modified") => {
            "Bad Request: message is not modified"
        }
        _ => "Telegram menolak permintaan.",
    };
    Err(ApiError {
        message: message.into(),
        code: Some(code),
        transport: false,
        retry_after: envelope
            .parameters
            .and_then(|p| p.retry_after)
            .filter(|s| code == 429 && *s <= RETRY_CAP_SECS),
    })
}

fn agent() -> Agent {
    Agent::config_builder()
        .https_only(true)
        .proxy(None)
        .max_redirects(0)
        .http_status_as_error(false)
        .timeout_global(Some(SHORT))
        .build()
        .into()
}

fn multipart(
    field: &str,
    filename: &str,
    chat: &str,
    caption: &str,
    parse_mode: &str,
    data: &str,
) -> Result<(String, Vec<u8>), ApiError> {
    // Check padded size before allocating the multipart body.
    let (limit, too_big) = if field == "photo" {
        (MAX_PHOTO, "Foto melebihi 10 MiB.")
    } else {
        (MAX_UPLOAD, "Berkas melebihi 20 MiB.")
    };
    if data.len() > limit.div_ceil(3) * 4 {
        return Err(too_big.into());
    }
    let decoded_bound = data.len().div_ceil(4) * 3;
    let padding = if data.ends_with("==") {
        2
    } else {
        usize::from(data.ends_with('='))
    };
    if decoded_bound.saturating_sub(padding) > limit {
        return Err(too_big.into());
    }
    let boundary = format!("----agenmini{:016x}", RandomState::new().hash_one(0u8));
    let mut head = String::new();
    for (name, value) in [
        ("chat_id", chat),
        ("caption", caption),
        ("parse_mode", parse_mode),
    ] {
        if !value.is_empty() {
            head.push_str(&format!("--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n"));
        }
    }
    head.push_str(&format!("--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\nContent-Type: application/octet-stream\r\n\r\n"));
    let mut body = head.into_bytes();
    let end = format!("\r\n--{boundary}--\r\n");
    body.reserve_exact(decoded_bound + end.len());
    B64.decode_vec(data, &mut body)
        .map_err(|_| ApiError::text("Isi berkas bukan base64 yang valid."))?;
    body.extend_from_slice(end.as_bytes());
    Ok((boundary, body))
}

pub struct Client {
    token: String,
    agent: Agent,
}

impl Client {
    pub fn new(token: &str) -> Result<Client, String> {
        if !token_shape(token) {
            return Err("Token Telegram tidak valid.".to_string());
        }
        Ok(Client {
            token: token.to_string(),
            agent: agent(),
        })
    }

    pub fn call(&self, method: &str, params: &RawValue) -> Result<Value, ApiError> {
        let params = params.get().trim();
        let params = if params == "null" { "{}" } else { params };
        if !params.starts_with('{') {
            return Err(ApiError::text("Parameter Telegram harus objek JSON."));
        }
        if method != "upload" && params.len() > MAX_REQUEST {
            return Err("Permintaan Telegram terlalu besar.".into());
        }
        match method {
            "upload" => self.upload(params),
            "download" => self.download(params),
            method if simple_method(method) => self.request(
                method,
                params.as_bytes(),
                Instant::now() + if method == "getUpdates" { POLL } else { SHORT },
            ),
            _ => Err(ApiError::text("Metode Telegram tidak didukung.")),
        }
    }

    fn url(&self, method: &str) -> String {
        format!("{DEFAULT_BASE}/bot{}/{method}", self.token)
    }

    fn request(&self, method: &str, body: &[u8], deadline: Instant) -> Result<Value, ApiError> {
        let url = self.url(method);
        let mut attempt = 0;
        loop {
            attempt += 1;
            let timeout = deadline.saturating_duration_since(Instant::now());
            if timeout.is_zero() {
                return Err(ApiError::transport());
            }
            let response = self
                .agent
                .post(&url)
                .config()
                .timeout_global(Some(timeout))
                .build()
                .header("Accept", "application/json")
                .header("Content-Type", "application/json")
                .send(body)
                .map_err(|_| ApiError::transport());
            let error = match response.and_then(|r| answer(method, r)) {
                Ok(result) => return Ok(result),
                Err(error) => error,
            };
            let retryable = attempt < MAX_ATTEMPTS
                && (error.retry_after.is_some() || (error.transport && read_only(method)));
            let delay = Duration::from_secs(error.retry_after.unwrap_or(1));
            if !retryable || delay >= deadline.saturating_duration_since(Instant::now()) {
                return Err(error);
            }
            std::thread::sleep(delay);
        }
    }

    fn upload(&self, params: &str) -> Result<Value, ApiError> {
        if params.len() > MAX_LINE {
            return Err("Permintaan Telegram terlalu besar.".into());
        }
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Upload<'a> {
            #[serde(borrow)]
            kind: Cow<'a, str>,
            #[serde(borrow)]
            chat_id: &'a RawValue,
            #[serde(borrow)]
            filename: Cow<'a, str>,
            #[serde(borrow)]
            data: Cow<'a, str>,
            #[serde(default, borrow)]
            caption: Cow<'a, str>,
            #[serde(default, borrow)]
            parse_mode: Cow<'a, str>,
        }
        let upload: Upload = serde_json::from_str(params)
            .map_err(|_| ApiError::text("Permintaan unggah tidak valid."))?;
        let field = match upload.kind.as_ref() {
            "photo" | "document" => upload.kind.as_ref(),
            _ => return Err(ApiError::text("Jenis unggahan tidak didukung.")),
        };
        let raw = upload.chat_id.get();
        let chat = raw
            .strip_prefix('"')
            .and_then(|s| s.strip_suffix('"'))
            .unwrap_or(raw);
        let digits = chat.strip_prefix('-').unwrap_or(chat);
        if digits.is_empty() || digits.len() > 32 || !digits.bytes().all(|b| b.is_ascii_digit()) {
            return Err("chat_id tidak valid.".into());
        }
        if upload.filename.len() > 1024 {
            return Err("Nama berkas terlalu panjang.".into());
        }
        if upload.caption.len() > 4 * MAX_CAPTION || upload.caption.chars().count() > MAX_CAPTION {
            return Err(ApiError::text("Caption terlalu panjang."));
        }
        if !matches!(
            upload.parse_mode.as_ref(),
            "" | "HTML" | "Markdown" | "MarkdownV2"
        ) {
            return Err(ApiError::text("parse_mode tidak didukung."));
        }
        let (boundary, body) = multipart(
            field,
            &safe_filename(&upload.filename),
            chat,
            &upload.caption,
            &upload.parse_mode,
            &upload.data,
        )?;
        let method = if field == "photo" {
            "sendPhoto"
        } else {
            "sendDocument"
        };
        let url = self.url(method);
        let response = self
            .agent
            .post(&url)
            .config()
            .timeout_global(Some(TRANSFER))
            .build()
            .header("Accept", "application/json")
            .header(
                "Content-Type",
                format!("multipart/form-data; boundary={boundary}"),
            )
            .send(body.as_slice())
            .map_err(|_| ApiError::transport())?;
        answer(method, response)
    }

    fn download(&self, params: &str) -> Result<Value, ApiError> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Download {
            file_id: String,
        }
        let request: Download = serde_json::from_str(params)
            .map_err(|_| ApiError::text("Permintaan unduh tidak valid."))?;
        if request.file_id.is_empty()
            || request.file_id.len() > 512
            || request.file_id.chars().any(char::is_control)
        {
            return Err(ApiError::text("file_id tidak valid."));
        }
        let deadline = Instant::now() + Duration::from_secs(85);
        let body = serde_json::to_vec(&json!({"file_id": request.file_id}))
            .map_err(|_| ApiError::text("file_id tidak valid."))?;
        let info = self.request("getFile", &body, deadline.min(Instant::now() + SHORT))?;
        if info
            .get("file_size")
            .and_then(Value::as_u64)
            .is_some_and(|n| n > MAX_DOWNLOAD as u64)
        {
            return Err("Berkas Telegram melebihi 20 MiB.".into());
        }
        let path = info
            .get("file_path")
            .and_then(Value::as_str)
            .ok_or_else(|| ApiError::text("Berkas Telegram tidak punya path."))?;
        if !safe_file_path(path) {
            return Err(ApiError::text("Path berkas Telegram tidak valid."));
        }
        let url = format!("{DEFAULT_BASE}/file/bot{}/{path}", self.token);
        let mut response = self
            .agent
            .get(&url)
            .config()
            .timeout_global(Some(deadline.saturating_duration_since(Instant::now())))
            .build()
            .call()
            .map_err(|_| ApiError::transport())?;
        if response.status().as_u16() != 200 {
            return Err(ApiError::text("Unduhan berkas Telegram gagal."));
        }
        if response
            .body()
            .content_length()
            .is_some_and(|n| n > MAX_DOWNLOAD as u64)
        {
            return Err("Berkas Telegram melebihi 20 MiB.".into());
        }
        let bytes = response
            .body_mut()
            .with_config()
            .limit(MAX_DOWNLOAD as u64)
            .read_to_vec()
            .map_err(|error| match error {
                ureq::Error::BodyExceedsLimit(_) => {
                    ApiError::text("Berkas Telegram melebihi 20 MiB.")
                }
                _ => ApiError::transport(),
            })?;
        let mut result = json!({"file_size": bytes.len(), "file_path": path});
        result["data"] = Value::String(B64.encode(bytes));
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_charset_blocks_path_and_query_injection() {
        assert!(token_shape("123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"));
        for bad in [
            "",
            "12345",
            "12345:",
            ":abc",
            "12345:ab/cd",
            "12345:ab?d",
            "12a:abcdefghij",
            "12345:ab cd",
            "12345:ab\nd",
            "1234567890123456789012345678901234567890:abcdefghij",
        ] {
            assert!(!token_shape(bad), "{bad}");
        }
    }

    #[test]
    fn file_path_rejects_traversal_and_absolute_paths() {
        assert!(safe_file_path("photos/file_1.png"));
        for bad in [
            "",
            "/etc/passwd",
            "../secret",
            "a/./b",
            "a/../../b",
            "a//b",
            "a?b",
            "a b",
        ] {
            assert!(!safe_file_path(bad), "{bad}");
        }
        assert_eq!(safe_filename("a\"b\\c\nd"), "abcd");
        assert_eq!(safe_filename("   "), "file");
    }
}

#[cfg(test)]
mod transport_tests;

//! OpenRouter's app PKCE flow: https://openrouter.ai/docs/guides/overview/auth/oauth
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine};
use sha2::{Digest, Sha256};
use std::io::{self, Read, Write};
use std::net::{Ipv4Addr, TcpListener, TcpStream};
use std::thread;
use std::time::{Duration, Instant};
use zeroize::Zeroizing;

use crate::{provider, Result};

pub(crate) fn nonce() -> Result<Zeroizing<String>> {
    let mut bytes = Zeroizing::new([0u8; 32]);
    getrandom::fill(&mut *bytes).map_err(|_| "Secure random source unavailable.")?;
    Ok(Zeroizing::new(URL_SAFE_NO_PAD.encode(bytes.as_slice())))
}

pub(crate) fn challenge(verifier: &str) -> String {
    URL_SAFE_NO_PAD.encode(Sha256::digest(verifier.as_bytes()))
}

fn authorization(host: &str, verifier: &str, state: &str) -> String {
    let mut query = form_urlencoded::Serializer::new(String::new());
    query.extend_pairs([
        ("callback_url", format!("http://{host}/callback").as_str()),
        ("code_challenge", &challenge(verifier)),
        ("code_challenge_method", "S256"),
        ("state", state),
        ("key_label", "Agenmini CLI"),
        ("limit", "1"),
        ("expiration", "1-hour"),
    ]);
    format!("https://openrouter.ai/auth?{}", query.finish())
}

enum Callback {
    Ignore,
    Denied,
    Code(Zeroizing<String>),
}

fn callback(request: &[u8], host: &str, state: &str) -> Callback {
    let mut headers = [httparse::EMPTY_HEADER; 64];
    let mut req = httparse::Request::new(&mut headers);
    if !matches!(req.parse(request), Ok(httparse::Status::Complete(_))) || req.method != Some("GET")
    {
        return Callback::Ignore;
    }
    let mut hosts = req
        .headers
        .iter()
        .filter(|h| h.name.eq_ignore_ascii_case("host"));
    if !matches!(hosts.next(), Some(h) if h.value.eq_ignore_ascii_case(host.as_bytes()))
        || hosts.next().is_some()
    {
        return Callback::Ignore;
    }
    let Some(query) = req.path.and_then(|p| p.strip_prefix("/callback?")) else {
        return Callback::Ignore;
    };
    let (mut code, mut returned_state, mut error) = (None, None, None);
    for (k, v) in form_urlencoded::parse(query.as_bytes()) {
        let slot = match k.as_ref() {
            "code" => &mut code,
            "state" => &mut returned_state,
            "error" => &mut error,
            _ => continue,
        };
        if slot.replace(v).is_some() {
            return Callback::Ignore;
        }
    }
    // OpenRouter need not echo state on denial. Never exchange a code without it.
    if error.is_some() && code.is_none() && returned_state.as_deref().is_none_or(|s| s == state) {
        return Callback::Denied;
    }
    match code {
        Some(c) if !c.is_empty() && error.is_none() && returned_state.as_deref() == Some(state) => {
            Callback::Code(Zeroizing::new(c.into_owned()))
        }
        _ => Callback::Ignore,
    }
}

fn receive(stream: &mut TcpStream, host: &str, state: &str, deadline: Instant) -> Callback {
    let mut buf = Zeroizing::new([0u8; 16384]);
    let mut n = 0;
    let deadline = deadline.min(Instant::now() + Duration::from_secs(2));
    while n < buf.len() {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() || stream.set_read_timeout(Some(remaining)).is_err() {
            break;
        }
        let Ok(read) = stream.read(&mut buf[n..]) else {
            break;
        };
        if read == 0 {
            break;
        }
        let start = n.saturating_sub(3);
        n += read;
        if buf[start..n].windows(4).any(|w| w == b"\r\n\r\n") {
            return callback(&buf[..n], host, state);
        }
    }
    Callback::Ignore
}

fn wait(
    listener: &TcpListener,
    host: &str,
    state: &str,
    timeout: Duration,
) -> Result<Zeroizing<String>> {
    listener
        .set_nonblocking(true)
        .map_err(|_| "Cannot configure callback listener.")?;
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        let (mut stream, _) = match listener.accept() {
            Ok(s) => s,
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                thread::sleep(Duration::from_millis(50));
                continue;
            }
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => return Err("Callback listener failed."),
        };
        // Some platforms inherit nonblocking mode from the listener.
        if stream.set_nonblocking(false).is_err() {
            continue;
        }
        let result = receive(&mut stream, host, state, deadline);
        let (status, body) = match result {
            Callback::Code(_) => (
                "200 OK",
                "Authorization received. Close this tab and return to Agenmini.",
            ),
            Callback::Denied => ("200 OK", "Authorization declined. Close this tab."),
            Callback::Ignore => ("400 Bad Request", "Not a matching authorization callback."),
        };
        if stream
            .set_write_timeout(Some(Duration::from_secs(1)))
            .is_ok()
        {
            let _ = write!(stream, "HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n{body}", body.len());
        }
        match result {
            Callback::Code(c) => return Ok(c),
            Callback::Denied => return Err("OpenRouter authorization declined."),
            Callback::Ignore => continue,
        }
    }
    Err("Login timed out after ten minutes. Restart to request a fresh code.")
}

pub(crate) fn login(agent: &ureq::Agent) -> Result<Zeroizing<String>> {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))
        .map_err(|_| "Cannot bind IPv4 loopback callback.")?;
    let port = listener
        .local_addr()
        .map_err(|_| "Cannot read callback port.")?
        .port();
    let host = format!("localhost:{port}");
    let verifier = nonce()?;
    let state = nonce()?;
    let link = authorization(&host, &verifier, &state);
    eprintln!("Open this URL in a browser on this computer. Verify localhost:{port} and review the key's spending limit and expiry before approving:\n{link}");
    let code = wait(&listener, &host, &state, Duration::from_secs(600))?;
    drop(listener);
    provider::exchange(agent, &code, &verifier)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rfc7636_challenge_and_no_verifier_in_link() {
        let v = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
        let link = authorization("localhost:17777", v, "state nonce");
        let query = link.strip_prefix("https://openrouter.ai/auth?").unwrap();
        let p: std::collections::HashMap<_, _> = form_urlencoded::parse(query.as_bytes()).collect();
        assert_eq!(
            p["code_challenge"],
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        );
        assert_eq!(p["callback_url"], "http://localhost:17777/callback");
        assert_eq!(p["code_challenge_method"], "S256");
        assert_eq!(p["state"], "state nonce");
        assert!(!link.contains(v));
    }

    #[test]
    fn callback_binds_code_to_request() {
        fn parse(path: &str, host: &str) -> Callback {
            callback(
                format!("GET {path} HTTP/1.1\r\nHost: {host}\r\n\r\n").as_bytes(),
                "localhost:42",
                "abc",
            )
        }
        for path in [
            "/callback?code=x",
            "/callback?state=abc&code=",
            "/callback?code=x&state=abc&state=abc",
            "/callback?state=abc&code=x&code=y",
            "/callback?code=x&state=wrong",
            "/other?code=x&state=abc",
            "/callback?error=denied&state=abc&code=x",
        ] {
            assert!(matches!(parse(path, "localhost:42"), Callback::Ignore));
        }
        let path = "/callback?code=x%2By&state=abc";
        assert!(matches!(parse(path, "attacker.example"), Callback::Ignore));
        assert!(matches!(parse(path, "localhost:42"), Callback::Code(c) if *c == "x+y"));
        assert!(matches!(
            parse("/callback?error=access_denied", "localhost:42"),
            Callback::Denied
        ));
    }
}

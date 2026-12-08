//! Private one-shot NDJSON bridge. No browser or loopback listener on this host.
use crate::{login, provider, Result};
use serde::{Deserialize, Serialize};
use std::fs::File;
use std::io::{self, IsTerminal, Read, Write};
use std::sync::mpsc;
use std::time::Duration;
use zeroize::Zeroizing;

const LINE: usize = 8192;

#[cfg(unix)]
fn pipe(handle: impl std::os::fd::AsFd) -> io::Result<File> {
    use std::os::unix::fs::FileTypeExt;
    let file = File::from(handle.as_fd().try_clone_to_owned()?);
    let ty = file.metadata()?.file_type();
    // Node may supply a socket pair instead of an anonymous FIFO.
    if ty.is_fifo() || ty.is_socket() {
        Ok(file)
    } else {
        Err(io::ErrorKind::InvalidInput.into())
    }
}

#[cfg(windows)]
fn pipe(handle: impl std::os::windows::io::AsHandle) -> io::Result<File> {
    use std::os::windows::io::AsRawHandle;
    #[link(name = "kernel32")]
    extern "system" {
        fn GetFileType(handle: std::os::windows::io::RawHandle) -> u32;
    }
    let file = File::from(handle.as_handle().try_clone_to_owned()?);
    // SAFETY: file owns the valid handle throughout this call. FILE_TYPE_PIPE = 3.
    if unsafe { GetFileType(file.as_raw_handle()) } == 3 {
        Ok(file)
    } else {
        Err(io::ErrorKind::InvalidInput.into())
    }
}

fn read_code(mut input: impl Read) -> Result<Zeroizing<String>> {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Grant {
        code: String,
    }
    let mut buf = Zeroizing::new([0u8; LINE]);
    let mut used = 0;
    while used < LINE {
        let n = input.read(&mut buf[used..]).map_err(|_| "Input failed")?;
        if n == 0 {
            break;
        }
        if let Some(pos) = buf[used..used + n].iter().position(|&b| b == b'\n') {
            if pos + 1 != n {
                return Err("Extra input");
            }
            let grant: Grant =
                serde_json::from_slice(&buf[..used + pos]).map_err(|_| "Invalid grant")?;
            let code = Zeroizing::new(grant.code);
            if code.is_empty() || code.len() > 4096 || !code.bytes().all(|b| b.is_ascii_graphic()) {
                return Err("Invalid code");
            }
            return Ok(code);
        }
        used += n;
    }
    Err("Missing or oversized grant")
}

fn emit(out: &mut impl Write, record: &impl Serialize) -> Result<()> {
    let mut buf = Zeroizing::new([0u8; LINE]);
    let mut writer = io::Cursor::new(&mut buf[..LINE - 1]);
    serde_json::to_writer(&mut writer, record).map_err(|_| "Oversized output")?;
    let len = writer.position() as usize;
    buf[len] = b'\n';
    out.write_all(&buf[..=len])
        .and_then(|_| out.flush())
        .map_err(|_| "Output failed")
}

fn session(
    input: impl Read + Send + 'static,
    mut out: impl Write,
    timeout: Duration,
    exchange: impl FnOnce(&str, &str) -> Result<Zeroizing<String>>,
) -> Result<()> {
    #[derive(Serialize)]
    struct Url {
        url: String,
    }
    #[derive(Serialize)]
    struct Key<'a> {
        key: &'a str,
    }
    let verifier = login::nonce()?;
    let url = format!("https://openrouter.ai/auth?code_challenge={}&code_challenge_method=S256&key_label=Agenmini&limit=1&expiration=1-hour", login::challenge(&verifier));
    emit(&mut out, &Url { url })?;
    let (tx, rx) = mpsc::sync_channel(1);
    // On timeout the one-shot process exits; no join on a blocked pipe read.
    std::thread::Builder::new()
        .spawn(move || {
            let _ = tx.send(read_code(input));
        })
        .map_err(|_| "Reader unavailable")?;
    let code = rx.recv_timeout(timeout).map_err(|_| "Grant timeout")??;
    let key = exchange(&code, &verifier)?;
    emit(&mut out, &Key { key: &key })
}

pub(crate) fn run() -> Result<()> {
    if io::stderr().is_terminal() {
        return Err("Private bridge required");
    }
    let input = pipe(io::stdin()).map_err(|_| "Input pipe required")?;
    let output = pipe(io::stdout()).map_err(|_| "Output pipe required")?;
    session(input, output, Duration::from_secs(300), |code, verifier| {
        provider::exchange(&provider::client(), code, verifier)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn headless_session_binds_exchange_to_emitted_challenge() {
        let mut out = Vec::new();
        let mut challenge = String::new();
        session(
            &b"{\"code\":\"owner-code\"}\n"[..],
            &mut out,
            Duration::from_secs(2),
            |code, verifier| {
                assert_eq!(code, "owner-code");
                challenge = login::challenge(verifier);
                Ok(Zeroizing::new("sample-key".into()))
            },
        )
        .unwrap();
        let output = String::from_utf8(out).unwrap();
        let (url, rest) = output.split_once('\n').unwrap();
        let record: serde_json::Value = serde_json::from_str(url).unwrap();
        let link = record["url"].as_str().unwrap();
        let query = link.strip_prefix("https://openrouter.ai/auth?").unwrap();
        let params: std::collections::HashMap<_, _> =
            form_urlencoded::parse(query.as_bytes()).collect();
        assert!(!params.contains_key("callback_url"));
        assert_eq!(params["code_challenge"], challenge);
        assert_eq!(params["code_challenge_method"], "S256");
        assert_eq!(rest, "{\"key\":\"sample-key\"}\n");
    }
    #[test]
    fn rejects_incomplete_ambiguous_or_oversized_grants() {
        for input in [
            "{}\n",
            "{\"code\":\"x\"}",
            "{\"code\":\"x\",\"code\":\"y\"}\n",
            "{\"code\":\"\"}\n",
            "{\"code\":\"x\",\"other\":0}\n",
            &" ".repeat(LINE),
        ] {
            assert!(read_code(input.as_bytes()).is_err());
        }
    }
    #[test]
    fn stalled_pipe_times_out_without_exchange() {
        struct Stall(mpsc::Receiver<()>);
        impl Read for Stall {
            fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
                let _ = self.0.recv();
                Ok(0)
            }
        }
        let (_release, stalled) = mpsc::channel();
        let mut out = Vec::new();
        assert!(
            session(Stall(stalled), &mut out, Duration::ZERO, |_, _| panic!(
                "unexpected exchange"
            ))
            .is_err()
        );
        assert_eq!(out.iter().filter(|&&b| b == b'\n').count(), 1);
    }
}

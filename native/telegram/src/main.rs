use agenmini_telegram::{ApiError, Client, HELP, MAX_LINE};
use serde::{Deserialize, Serialize};
use serde_json::{json, value::RawValue, Value};
use std::io::{self, BufRead, BufReader, BufWriter, Read, Write};
use std::sync::{mpsc, Arc, Mutex};
use std::thread;

/// Bounded worker pool: one long getUpdates must not block a send.
const WORKERS: usize = 4;
const MAX_HANDSHAKE: usize = 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request<'a> {
    id: u64,
    method: &'a str,
    #[serde(borrow)]
    params: Option<&'a RawValue>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Handshake {
    token: String,
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let mut args = std::env::args_os().skip(1);
    match args.next() {
        None => {}
        Some(arg) if arg == "--help" => {
            println!("{HELP}");
            return Ok(());
        }
        Some(_) => return Err("Argumen tidak valid. Gunakan --help.".into()),
    }
    if args.next().is_some() {
        return Err("Argumen tidak valid. Gunakan --help.".into());
    }
    let stdin = io::stdin();
    let mut reader = BufReader::new(stdin.lock());
    let line = read_line(&mut reader, MAX_HANDSHAKE)
        .map_err(|_| "Handshake Telegram gagal dibaca.".to_string())?
        .ok_or("Handshake Telegram tidak ada.")?;
    let handshake: Handshake =
        serde_json::from_slice(&line).map_err(|_| "Handshake Telegram tidak valid.".to_string())?;
    let client = match Client::new(&handshake.token) {
        Ok(client) => Arc::new(client),
        Err(error) => {
            println!("{}", json!({"ready": false, "error": error}));
            return Err(error);
        }
    };
    println!("{}", json!({"ready": true}));
    drop(handshake);
    drop(line);
    serve(client, reader).map_err(|_| "Protokol Telegram terputus.".into())
}

fn serve(client: Arc<Client>, mut reader: impl BufRead) -> io::Result<()> {
    // Rendezvous: never queue a backlog of ~27 MiB base64 request frames.
    let (sender, receiver) = mpsc::sync_channel::<Vec<u8>>(0);
    let receiver = Arc::new(Mutex::new(receiver));
    let mut workers = Vec::new();
    for _ in 0..WORKERS {
        let receiver = receiver.clone();
        let client = client.clone();
        workers.push(thread::spawn(move || loop {
            let line = { receiver.lock().unwrap().recv() };
            let Ok(line) = line else { break };
            if respond(&client, &line).is_err() {
                // No way to correlate the outstanding mutations. Fail closed.
                std::process::exit(1);
            }
        }));
    }
    loop {
        match read_line(&mut reader, MAX_LINE) {
            Ok(None) => break,
            Ok(Some(line)) if line.iter().all(u8::is_ascii_whitespace) => continue,
            Ok(Some(line)) => sender.send(line).map_err(|_| io::ErrorKind::BrokenPipe)?,
            Err(error) => return Err(error),
        }
    }
    drop(sender);
    for worker in workers {
        worker
            .join()
            .map_err(|_| io::Error::other("worker failed"))?;
    }
    Ok(())
}

fn respond(client: &Client, line: &[u8]) -> io::Result<()> {
    #[derive(Deserialize)]
    struct Id {
        id: u64,
    }
    #[derive(Serialize)]
    struct Success {
        id: u64,
        ok: bool,
        result: Value,
    }
    let request: Request = match serde_json::from_slice(line) {
        Ok(request) => request,
        Err(_) => {
            let Id { id } = serde_json::from_slice(line)?;
            return emit(
                &json!({"id": id, "ok": false, "description": "Permintaan Telegram tidak valid."}),
            );
        }
    };
    let id = request.id;
    match client.call(request.method, request.params.unwrap_or(RawValue::NULL)) {
        Ok(result) => emit(&Success {
            id,
            ok: true,
            result,
        }),
        Err(error) => emit(&error_body(id, &error)),
    }
}

fn error_body(id: u64, error: &ApiError) -> Value {
    let mut body = serde_json::Map::new();
    body.insert("id".into(), json!(id));
    body.insert("ok".into(), json!(false));
    body.insert("description".into(), json!(error.message));
    if let Some(code) = error.code {
        body.insert("error_code".into(), json!(code));
    }
    if error.transport {
        body.insert("transport".into(), json!(true));
    }
    Value::Object(body)
}

fn emit(value: &impl Serialize) -> io::Result<()> {
    let mut out = BufWriter::new(io::stdout().lock());
    serde_json::to_writer(&mut out, value)?;
    out.write_all(b"\n")?;
    out.flush()
}

/// Read one newline-terminated line without ever buffering more than the cap.
fn read_line(reader: &mut impl BufRead, limit: usize) -> io::Result<Option<Vec<u8>>> {
    let mut line = Vec::new();
    reader.take(limit as u64).read_until(b'\n', &mut line)?;
    match line.last() {
        None => Ok(None),
        Some(b'\n') => Ok(Some(line)),
        _ => Err(io::Error::new(io::ErrorKind::InvalidData, "invalid frame")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_lines_and_stops_at_the_size_cap() {
        let mut ok = BufReader::new(&b"one\ntwo\n"[..]);
        assert_eq!(
            read_line(&mut ok, 4).unwrap().as_deref(),
            Some(&b"one\n"[..])
        );
        assert_eq!(
            read_line(&mut ok, 4).unwrap().as_deref(),
            Some(&b"two\n"[..])
        );
        assert_eq!(read_line(&mut ok, 4).unwrap(), None);
        assert!(read_line(&mut &b"long\n"[..], 4).is_err());
        assert!(read_line(&mut &b"end"[..], 4).is_err());
    }
}

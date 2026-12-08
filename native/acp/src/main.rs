//! One prompt on stdin, one text answer on stdout, fixed diagnostics on stderr.
//! https://antigravity.google/docs/ide/extensions/acp/ documents the command and auth IDs.
mod protocol;
#[cfg(test)]
mod tests;

use protocol::Result;
use std::env;
use std::io::{self, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Command, ExitCode, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

const TIMEOUT: &str = "Waktu tunggu ACP habis.";
const INPUT: usize = 96 * 1024;
const NULL: &str = if cfg!(windows) { "NUL" } else { "/dev/null" };

fn bounded<T: Send + 'static>(
    end: Instant,
    f: impl FnOnce() -> Result<T> + Send + 'static,
) -> Result<T> {
    // A full pipe (including blocked writes), partial frame, or unclosed stdin must not stall shutdown.
    let (tx, rx) = mpsc::sync_channel(1);
    thread::spawn(move || {
        let _ = tx.send(f());
    });
    match rx.recv_timeout(end.saturating_duration_since(Instant::now())) {
        Ok(result) => result,
        Err(mpsc::RecvTimeoutError::Timeout) => Err(TIMEOUT),
        Err(_) => Err("Pekerja ACP berhenti."),
    }
}

fn run() -> Result<()> {
    if env::args_os().len() != 1 {
        return Err("Kirim teks melalui stdin tanpa argumen CLI.");
    }
    let end = Instant::now() + Duration::from_secs(120);
    let exe = PathBuf::from(env::var_os("AGEN_AGY_BIN").ok_or("Konfigurasikan AGEN_AGY_BIN.")?);
    let home = PathBuf::from(env::var_os("AGEN_AGY_HOME").ok_or("Konfigurasikan AGEN_AGY_HOME.")?);
    if !exe.is_absolute() || !exe.is_file() || !home.is_absolute() || !home.is_dir() {
        return Err("Executable atau profil privat agy belum disiapkan admin.");
    }
    #[cfg(windows)]
    if !exe
        .extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| ext.eq_ignore_ascii_case("exe"))
    {
        return Err("Pilih executable agy .exe.");
    }
    let cwd = env::current_dir()
        .map_err(|_| "Workspace ACP tidak dapat dibuka.")?
        .into_os_string()
        .into_string()
        .map_err(|_| "ACP memerlukan path UTF-8.")?;
    let prompt = bounded(end, || {
        let mut text = String::new();
        io::stdin()
            .take(INPUT as u64 + 1)
            .read_to_string(&mut text)
            .map_err(|_| "Prompt harus berupa teks UTF-8.")?;
        if text.trim().is_empty() || text.len() > INPUT {
            return Err("Prompt kosong atau terlalu panjang.");
        }
        Ok(text)
    })?;
    let key = env::var("AGEN_AGY_API_KEY").ok().filter(|k| !k.is_empty());
    let mut cmd = Command::new(exe);
    cmd.args([
        "acp",
        "--sandbox",
        "--disable-telemetry",
        "--log-file",
        NULL,
    ])
    .env_clear()
    .env("HOME", &home)
    .env("USERPROFILE", &home)
    .env("XDG_CONFIG_HOME", home.join(".config"))
    .env("XDG_DATA_HOME", home.join(".local/share"))
    .env("XDG_CACHE_HOME", home.join(".cache"))
    .env("APPDATA", home.join("AppData/Roaming"))
    .env("LOCALAPPDATA", home.join("AppData/Local"))
    .stdin(Stdio::piped())
    .stdout(Stdio::piped())
    .stderr(Stdio::null());
    #[cfg(unix)]
    cmd.env("PATH", "/usr/local/bin:/usr/bin:/bin");
    #[cfg(windows)]
    {
        let root = PathBuf::from(env::var_os("SystemRoot").ok_or("SystemRoot tidak tersedia.")?);
        cmd.env("SystemRoot", &root)
            .env("PATH", root.join("System32"));
        for name in ["TEMP", "TMP"] {
            if let Some(v) = env::var_os(name) {
                cmd.env(name, v);
            }
        }
    }
    if let Some(k) = &key {
        cmd.env("GEMINI_API_KEY", k);
    }
    let mut agent = cmd
        .spawn()
        .map_err(|_| "Tidak dapat menjalankan agy resmi; periksa versi ACP dan izin executable.")?;
    let input = agent.stdin.take().unwrap();
    let output = agent.stdout.take().unwrap();
    let result = bounded(end, move || {
        let text = protocol::turn(BufReader::new(output), input, &cwd, &prompt, key.as_deref())?;
        io::stdout()
            .lock()
            .write_all(text.as_bytes())
            .map_err(|_| "Penerima jawaban ACP ditutup.")
    });
    // The harness also owns the process group / Windows Job, including agent descendants.
    let _ = agent.kill();
    let _ = agent.wait();
    result
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("{msg}");
            if msg == protocol::AUTH {
                ExitCode::from(2)
            } else {
                ExitCode::FAILURE
            }
        }
    }
}

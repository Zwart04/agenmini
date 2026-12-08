use agenmini_chat::{infer, Failure};
use std::io::{self, Read};

const HELP: &str = r#"agenmini-chat: text-only loopback inference. One JSON turn on stdin.
Example: {"address":"127.0.0.1:8080","model":"tiny","capacity":4096,"max_tokens":256,"messages":[{"role":"user","content":"Hello"}]}
Optional api_key goes in stdin, never argv. capacity and max_tokens are token budgets.
Outputs JSON {content,tool_calls,stats}. Failure: nonzero exit, stderr diagnostic;
stdout may contain {stats} for a metered but rejected completion. No retries or streaming."#;

fn run() -> Result<(), Failure> {
    let mut args = std::env::args_os().skip(1);
    if let Some(arg) = args.next() {
        if arg == "--help" && args.next().is_none() {
            println!("{HELP}");
            return Ok(());
        }
        return Err("Argumen tidak valid. Gunakan --help.".into());
    }
    let mut input = Vec::new();
    io::stdin()
        .take(131073)
        .read_to_end(&mut input)
        .map_err(|_| "Input gagal.")?;
    if input.len() > 131072 {
        return Err("Input terlalu besar.".into());
    }
    let turn = serde_json::from_slice(&input).map_err(|_| "Input tidak valid.")?;
    let reply = infer(turn)?;
    println!(
        "{}",
        serde_json::to_string(&reply).map_err(|_| "Output gagal.")?
    );
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        if let Some(stats) = &error.stats {
            println!("{}", serde_json::json!({"stats":stats}));
        }
        eprintln!("{error}");
        std::process::exit(1);
    }
}

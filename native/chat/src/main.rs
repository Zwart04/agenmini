use agenmini_chat::{
    decide,
    decision::{Decision, HostMessage},
    infer, infer_direct, Failure, Turn, MAX_INPUT,
};
use serde::Deserialize;
use std::io::{self, Read};

const HELP: &str = r#"agenmini-chat: loopback inference. One JSON turn on stdin.
Example: {"address":"127.0.0.1:8080","model":"tiny","capacity":4096,"max_tokens":256,"messages":[{"role":"user","content":"Hello"}]}
Optional api_key goes in stdin, never argv. capacity and max_tokens are token budgets.
Default: text only. --decision: {turn, decision: {tools: [function declarations], allow_answer: bool}}.
--direct: private text-only turn; fits bounded history without a tool schema or JSON answer grammar.
Decision turn.messages also accepts host assistant tool_calls (function.name and arguments object)
and matching tool messages (tool_name and string content). Stdin limit: 128 KiB UTF-8 JSON.
Decision mode proposes one validated action or answer. It cannot execute tools.
Outputs JSON {content,tool_calls,stats}. Failure: nonzero exit, stderr diagnostic;
stdout may contain {stats} for a metered but rejected completion. No retries or streaming."#;

fn run() -> Result<(), Failure> {
    let mut args = std::env::args_os().skip(1);
    let mode = args.next();
    if args.next().is_some() {
        return Err("Argumen tidak valid.".into());
    }
    if let Some(arg) = &mode {
        if arg == "--help" {
            println!("{HELP}");
            return Ok(());
        }
        if arg != "--decision" && arg != "--direct" {
            return Err("Argumen tidak valid. Gunakan --help.".into());
        }
    }
    let mut input = Vec::new();
    io::stdin()
        .take(MAX_INPUT as u64 + 1)
        .read_to_end(&mut input)
        .map_err(|_| "Input gagal.")?;
    if input.len() > MAX_INPUT {
        return Err("Input terlalu besar.".into());
    }
    let reply = if mode.as_deref() == Some(std::ffi::OsStr::new("--decision")) {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Input {
            turn: Turn<HostMessage>,
            decision: Decision,
        }
        let input: Input =
            serde_json::from_slice(&input).map_err(|_| "Input keputusan tidak valid.")?;
        decide(input.turn, input.decision)?
    } else if mode.is_some() {
        infer_direct(
            serde_json::from_slice(&input).map_err(|_| "Input chat pribadi tidak valid.")?,
        )?
    } else {
        infer(serde_json::from_slice(&input).map_err(|_| "Input tidak valid.")?)?
    };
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
        } else if error.message == agenmini_chat::CONTEXT_FULL {
            // Pre-dispatch context rejection, not a metered inference failure.
            println!("{{\"error\":\"context_length_exceeded\"}}");
        }
        eprintln!("{error}");
        std::process::exit(1);
    }
}

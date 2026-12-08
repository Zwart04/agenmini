mod login;
mod provider;
mod web;

use std::ffi::OsString;
use std::io::{self, BufRead, IsTerminal, Read, Write};
use std::process::ExitCode;

use provider::Message;
type Result<T, E = &'static str> = std::result::Result<T, E>;

const HELP: &str = "Usage: agenmini-oauth chat --model <OpenRouter model ID>\n\nExample: agenmini-oauth chat --model openrouter/free\n\nRequires an interactive terminal, an OpenRouter account with access to the chosen model,\nand a browser on this computer that can reach localhost over IPv4. No client ID,\nAPI-key argument, browser automation, or external router. Open the printed URL\nin your browser, review spending limit and expiry, and approve. Requests use\nyour OpenRouter account and may cost money. Type one message per line; /quit\nor EOF ends the session. Chat history and key are not saved by this program.\nEnding chat does not revoke the provider-side key: revoke at https://openrouter.ai/settings/keys.";

fn model_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 200
        && !value.starts_with('-')
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.:/~".contains(&b))
        && !value.contains("://")
}

fn displayable(answer: &str, key: &str) -> String {
    // Model text is untrusted terminal input, not executable commands/ANSI.
    answer
        .replace(key, "[redacted]")
        .chars()
        .map(|c| match c {
            '\n' | '\t' => c,
            c if c.is_control()
                || matches!(c, '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}') =>
            {
                '\u{fffd}'
            }
            c => c,
        })
        .collect()
}

fn chat(model: &str) -> Result<()> {
    if !(io::stdin().is_terminal() && io::stdout().is_terminal() && io::stderr().is_terminal()) {
        return Err(
            "Interactive terminal required for login and chat; redirects are not supported.",
        );
    }
    let agent = provider::client();
    let key = login::login(&agent)?;
    eprintln!("Connected. Messages and conversation context go to OpenRouter. /quit ends chat.");
    let mut history = Vec::new();
    let mut input = io::stdin().lock();
    for _ in 0..32 {
        let text = loop {
            print!("you> ");
            io::stdout()
                .flush()
                .map_err(|_| "Cannot write to terminal.")?;
            let mut line = String::new();
            if (&mut input)
                .take(16385)
                .read_line(&mut line)
                .map_err(|_| "Cannot read UTF-8 input.")?
                == 0
            {
                return Ok(());
            }
            if line.len() > 16384 {
                return Err("Message exceeds 16 KiB. Session ended.");
            }
            line.truncate(line.trim_end_matches(['\r', '\n']).len());
            if line.trim() == "/quit" {
                return Ok(());
            }
            if !line.trim().is_empty() {
                break line;
            }
        };
        history.push(Message {
            role: "user",
            content: text,
        });
        let answer = provider::complete(&agent, &key, model, &history)?;
        let text = displayable(&answer, &key);
        println!("assistant> {text}");
        history.push(Message {
            role: "assistant",
            content: text,
        });
    }
    eprintln!("Session ended after 32 turns.");
    Ok(())
}

fn run(args: &[OsString]) -> Result<()> {
    match args {
        [] => println!("{HELP}"),
        [help] if help == "-h" || help == "--help" => println!("{HELP}"),
        [cmd, flag, model] if cmd == "chat" && flag == "--model" => {
            let model = model
                .to_str()
                .filter(|s| model_id(s))
                .ok_or("Invalid OpenRouter model ID.")?;
            chat(model)?;
        }
        _ => return Err("Invalid arguments. Run agenmini-oauth --help; do not pass credentials."),
    }
    Ok(())
}

fn main() -> ExitCode {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if matches!(args.as_slice(), [cmd] if cmd == "web-login") {
        return if web::run().is_ok() {
            ExitCode::SUCCESS
        } else {
            ExitCode::FAILURE
        };
    }
    match run(&args) {
        Ok(()) => ExitCode::SUCCESS,
        Err(msg) => {
            eprintln!("{msg}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn untrusted_output_cannot_control_terminal_or_echo_bearer() {
        assert_eq!(
            displayable("\x1b[2J\rtest\nsecret-token", "secret-token"),
            "�[2J�test\n[redacted]"
        );
    }
}

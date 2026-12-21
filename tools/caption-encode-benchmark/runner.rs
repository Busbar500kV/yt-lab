//! Execute the same FFmpeg stage vectors as the Python runner.

use std::env;
use std::error::Error;
use std::ffi::{OsStr, OsString};
use std::process::{Command, Stdio};
use std::time::Instant;

fn run() -> Result<(), Box<dyn Error>> {
    let arguments: Vec<OsString> = env::args_os().skip(1).collect();
    let stages: Vec<_> = arguments
        .split(|argument| argument == OsStr::new("--next-stage"))
        .collect();
    if stages.iter().any(|stage| stage.is_empty()) {
        return Err("empty stage".into());
    }

    for stage in stages {
        let (program, arguments) = stage.split_first().ok_or("empty stage")?;
        let start = Instant::now();
        let status = Command::new(program)
            .args(arguments)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .status()?;
        let elapsed = start.elapsed().as_nanos();
        if !status.success() {
            return Err(format!("FFmpeg stage failed: {status}").into());
        }
        println!("{elapsed}");
    }
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

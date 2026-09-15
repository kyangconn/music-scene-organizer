// Package cli implements the mso command line: it parses arguments, dispatches
// to commands, and owns the user-facing command list.
//
// The command list only advertises behavior that exists. Commands are
// registered as their modules land, so the CLI never promises a capability that
// would silently do nothing.
package cli

import (
	"fmt"
	"io"
	"strings"

	"github.com/kyangconn/music-scene-organizer/internal/buildinfo"
)

// ProgramName prefixes usage text and error messages.
const ProgramName = "mso"

// command is one entry in the command table.
type command struct {
	name  string
	usage string
	run   func(args []string, stdout, stderr io.Writer) error
}

// commands returns the complete command surface in the order it is listed to
// the user.
func commands() []command {
	return []command{
		{name: "config", usage: "Show the effective configuration", run: runConfig},
		{name: "help", usage: "Show this message", run: runHelp},
		{name: "scan", usage: "List audio files under the configured roots (read-only)", run: runScan},
		{name: "version", usage: "Print the version", run: runVersion},
	}
}

// Run performs one command-line invocation. Normal output goes to stdout,
// diagnostics to stderr, and failures are returned instead of exiting so the
// dispatch stays testable.
func Run(args []string, stdout, stderr io.Writer) error {
	if len(args) == 0 {
		writeUsage(stdout)
		return nil
	}

	name := args[0]
	if strings.HasPrefix(name, "-") {
		switch name {
		case "-h", "-help", "--help":
			writeUsage(stdout)
			return nil
		case "-version", "--version":
			fmt.Fprintln(stdout, buildinfo.Version)
			return nil
		default:
			return fmt.Errorf("unknown flag %q (run %q to list commands)", name, ProgramName+" help")
		}
	}

	for _, cmd := range commands() {
		if cmd.name == name {
			return cmd.run(args[1:], stdout, stderr)
		}
	}
	return fmt.Errorf("unknown command %q (run %q to list commands)", name, ProgramName+" help")
}

func runHelp(_ []string, stdout, _ io.Writer) error {
	writeUsage(stdout)
	return nil
}

func runVersion(_ []string, stdout, _ io.Writer) error {
	fmt.Fprintln(stdout, buildinfo.Version)
	return nil
}

// writeUsage prints the command list.
func writeUsage(w io.Writer) {
	fmt.Fprintf(w, `%s - local music scene organizer

Usage:
  %s <command> [flags]

Commands:
`, ProgramName, ProgramName)
	for _, cmd := range commands() {
		fmt.Fprintf(w, "  %-9s %s\n", cmd.name, cmd.usage)
	}
}

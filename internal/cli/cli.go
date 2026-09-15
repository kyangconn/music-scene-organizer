// Package cli implements the mso command line: it parses arguments, dispatches
// to commands, and owns the user-facing command list.
//
// The command list only advertises behavior that exists. Commands are
// registered as their modules land, so the CLI never promises a capability that
// would silently do nothing.
package cli

import (
	"errors"
	"flag"
	"fmt"
	"io"

	"github.com/kyangconn/music-scene-organizer/internal/buildinfo"
)

// ProgramName prefixes usage text and error messages.
const ProgramName = "mso"

// Run performs one command-line invocation. Normal output goes to stdout,
// diagnostics to stderr, and failures are returned instead of exiting so the
// dispatch stays testable.
func Run(args []string, stdout, stderr io.Writer) error {
	flags := flag.NewFlagSet(ProgramName, flag.ContinueOnError)
	flags.SetOutput(stderr)
	flags.Usage = func() { writeUsage(stderr) }

	showVersion := flags.Bool("version", false, "print the version and exit")
	if err := flags.Parse(args); err != nil {
		// -h and -help are successful requests for usage, not failures.
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return err
	}
	if *showVersion {
		fmt.Fprintln(stdout, buildinfo.Version)
		return nil
	}

	command := "help"
	if flags.NArg() > 0 {
		command = flags.Arg(0)
	}

	switch command {
	case "help":
		writeUsage(stdout)
		return nil
	case "version":
		fmt.Fprintln(stdout, buildinfo.Version)
		return nil
	default:
		return fmt.Errorf("unknown command %q (run %q to list commands)", command, ProgramName+" help")
	}
}

// writeUsage prints the command list.
func writeUsage(w io.Writer) {
	fmt.Fprintf(w, `%s - local music scene organizer

Usage:
  %s <command> [flags]

Commands:
  help      Show this message
  version   Print the version
`, ProgramName, ProgramName)
}

// Command mso is the local music scene organizer.
//
// It scans controlled local directories, derives explainable scene presets from
// metadata and optional audio evidence, and exports the result as playlists a
// desktop player can import directly. It is local-first: source audio files are
// never moved, rewritten, or deleted, and no network service is required for
// scanning, classifying, or exporting.
package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
)

const (
	// programName prefixes usage text and error messages.
	programName = "mso"

	// version is the development version. Release builds override it with
	// -ldflags "-X main.version=<version>".
	version = "0.1.0-dev"
)

func main() {
	if err := run(os.Args[1:], os.Stdout, os.Stderr); err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", programName, err)
		os.Exit(1)
	}
}

// run performs one command-line invocation. Normal output goes to stdout,
// diagnostics to stderr, and failures are returned instead of exiting so the
// command dispatch stays testable.
func run(args []string, stdout, stderr io.Writer) error {
	flags := flag.NewFlagSet(programName, flag.ContinueOnError)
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
		fmt.Fprintln(stdout, version)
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
		fmt.Fprintln(stdout, version)
		return nil
	default:
		return fmt.Errorf("unknown command %q (run %q to list commands)", command, programName+" help")
	}
}

// writeUsage prints the command list. It grows with the command set; commands
// are registered only once their module actually exists, so the list never
// advertises behavior that is not implemented yet.
func writeUsage(w io.Writer) {
	fmt.Fprintf(w, `%s - local music scene organizer

Usage:
  %s <command> [flags]

Commands:
  help      Show this message
  version   Print the version
`, programName, programName)
}

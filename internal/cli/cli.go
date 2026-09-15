// Package cli implements the mso command line: it parses arguments, dispatches
// to commands, and owns the user-facing command list.
//
// Every optional capability is declared with the configuration switch that
// turns it on. Commands whose module has not landed yet are listed separately
// as declared-but-unimplemented and fail with an explicit message, so the CLI
// never quietly does nothing.
package cli

import (
	"fmt"
	"io"
	"sort"
	"strings"

	"github.com/kyangconn/music-scene-organizer/internal/buildinfo"
)

// ProgramName prefixes usage text and error messages.
const ProgramName = "mso"

// command is one runnable entry in the command table.
type command struct {
	name        string
	usage       string
	implemented bool
	run         func(args []string, stdout, stderr io.Writer) error
}

// commandTable returns every command the CLI accepts: the built-ins plus the
// capabilities that have a command, sorted by name.
func commandTable() []command {
	table := []command{
		{name: "config", usage: "Show the effective configuration", implemented: true, run: runConfig},
		{name: "help", usage: "Show this message", implemented: true, run: runHelp},
		{name: "version", usage: "Print the version", implemented: true, run: runVersion},
	}
	for _, capability := range capabilities() {
		if capability.command == "" {
			continue
		}
		table = append(table, command{
			name:        capability.command,
			usage:       capability.usage,
			implemented: capability.implemented,
			run:         capability.run,
		})
	}
	sort.Slice(table, func(i, j int) bool { return table[i].name < table[j].name })
	return table
}

// pendingCapabilities returns the declared capabilities whose module has not
// landed yet.
func pendingCapabilities() []capability {
	var pending []capability
	for _, capability := range capabilities() {
		if capability.command != "" && !capability.implemented {
			pending = append(pending, capability)
		}
	}
	return pending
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

	for _, cmd := range commandTable() {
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

// writeUsage prints the implemented command list, followed by the commands
// that are declared but not implemented yet.
func writeUsage(w io.Writer) {
	fmt.Fprintf(w, `%s - local music scene organizer

Usage:
  %s <command> [flags]

Commands:
`, ProgramName, ProgramName)
	for _, cmd := range commandTable() {
		if !cmd.implemented {
			continue
		}
		fmt.Fprintf(w, "  %-9s %s\n", cmd.name, cmd.usage)
	}

	pending := pendingCapabilities()
	if len(pending) == 0 {
		return
	}
	fmt.Fprint(w, "\nDeclared but not implemented yet, each behind a configuration switch:\n")
	for _, capability := range pending {
		fmt.Fprintf(w, "  %-9s %s\n", capability.command, capability.usage)
		fmt.Fprintf(w, "  %-9s switch: %s\n", "", capability.switches)
	}
}

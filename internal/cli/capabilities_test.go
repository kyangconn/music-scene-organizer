package cli

import (
	"bytes"
	"strings"
	"testing"
)

func TestPendingCommandFailsWhenItsSwitchIsOff(t *testing.T) {
	path := writeConfigFile(t, "roots: []\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"export", "--config", path}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for an unimplemented command")
	}
	if !strings.Contains(err.Error(), "turned off") {
		t.Errorf("error = %q, want it to report the switch state", err)
	}
	if !strings.Contains(err.Error(), "export.m3u8.enabled") {
		t.Errorf("error = %q, want it to name the switch", err)
	}
}

func TestPendingCommandFailsWhenItsSwitchIsOn(t *testing.T) {
	path := writeConfigFile(t, "export:\n  m3u8:\n    enabled: true\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"export", "--config", path}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for an unimplemented command")
	}
	if !strings.Contains(err.Error(), "not implemented yet") {
		t.Errorf("error = %q, want it to state the gap explicitly", err)
	}
}

func TestPendingCommandRejectsUnexpectedArgument(t *testing.T) {
	path := writeConfigFile(t, "sync:\n  enabled: true\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"sync", "now", "--config", path}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for an unexpected argument")
	}
	if !strings.Contains(err.Error(), "now") {
		t.Errorf("error = %q, want it to name the argument", err)
	}
}

func TestHelpListsPendingCommandsWithTheirSwitches(t *testing.T) {
	var stdout, stderr bytes.Buffer

	if err := Run([]string{"help"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	out := stdout.String()
	if !strings.Contains(out, "not implemented yet") {
		t.Errorf("help does not mark the pending commands:\n%s", out)
	}
	for _, capability := range pendingCapabilities() {
		if !strings.Contains(out, capability.command) {
			t.Errorf("help does not list pending command %q:\n%s", capability.command, out)
		}
		if !strings.Contains(out, capability.switches) {
			t.Errorf("help does not name the switch for %q:\n%s", capability.command, out)
		}
	}
}

func TestConfigReportsCapabilityStatus(t *testing.T) {
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	t.Chdir(t.TempDir())

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"config"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	out := stdout.String()
	if !strings.Contains(out, "Capabilities") {
		t.Errorf("output has no capability table:\n%s", out)
	}
	if !strings.Contains(out, "scan") || !strings.Contains(out, "implemented") {
		t.Errorf("output does not show the implemented scan capability:\n%s", out)
	}
	if !strings.Contains(out, "not implemented yet") {
		t.Errorf("output does not mark the pending capabilities:\n%s", out)
	}
}

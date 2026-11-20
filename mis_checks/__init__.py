"""mis_checks -- pure-Python contract/model checks distilled from the Spike 0 findings.

Everything here is side-effect free (no Excel, SQL, Docker, network, subprocess, credentials). The functions are *models of the acceptance
contract* and *readers of OOXML files*; they are NOT a substitute for validating Excel itself (see tests marked `excel_integration`, which are
NOT_RUN unless a supervised interactive-Excel run is explicitly performed)."""
CHECKS_VERSION = "0.1.0-gate0-regression"

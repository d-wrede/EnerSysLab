# Historical Tempelhof regression configurations

These shared fixtures preserve the original mixed/stratified TRY application,
direct-buffer comparisons and C3 modular migration. They are required by existing
synthetic regressions and explicit historical comparison scripts, not supported
current project entry points. Do not add task-specific variants here.

Moved from `projects/schloss_tempelhof/` without changing physical parameters,
controls or numerical settings. Relative weather/demand paths still resolve to
repository-local ignored `data/`; the engineering fixture references the retained
C3 benchmark plant under `projects/schloss_tempelhof/benchmarks/`.
Synthetic tests replace private forcing with small generated inputs.

Current application entry points are indexed in the
[project README](../../../projects/schloss_tempelhof/README.md).
Configurations without an executable regression use belong in Git history.

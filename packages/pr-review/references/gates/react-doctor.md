# Gate: react-doctor

Required only when the review range touches `.tsx` files.

1. Run the command from settings (`review.gates.react-doctor.cmd`, default
   `npx -y react-doctor@0.9.23 --no-telemetry`) in the package that owns the
   changed `.tsx` files.
2. Keep only diagnostics in files of the review range. Turn errors into
   🟡 candidates (🔴 when they break rendering or hooks rules) with
   `hunter: "react-doctor"` and send them through the panel and the tally.
3. Record `pass` when nothing survives, `fail` otherwise. If the tool cannot
   run (no network, no Node), record `skipped` with the reason; a required
   gate that is skipped keeps the review from converging, so a human decides.

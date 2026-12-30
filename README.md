# Offline merchant checkout

One synthetic invoice for 100 integer units to shop-17 on SIM:offline requires two confirmations. The merchant can lose paid status. No funds, keys, network calls, node configuration or fulfillment.

## Reproduce

Tested on Linux x86-64 with [Blood 0.0.27](https://github.com/anomalyco/blood/releases/tag/v0.0.27) b574eb11 (keep its std-store and share beside the executable), Clang 19.1.7 with system C development tools, Python 3.12 with sqlite3, and a POSIX shell. Put blood, clang and python3 on PATH. No pip packages or dependency downloads are needed. The ZIP contains source only. From the extracted merchant directory run

    sh verify.sh

This checks and lints the workspace, runs both upstream suites in VM and native modes, builds ./bridge, runs the integration tests and prints the demo. To repeat only the demo after building, run

    python3 merchant.py

Compare with RESULTS.txt. The demo uses a fresh temporary database and cleans it up on exit. Each run starts at genesis. To examine a specific result with full hashes after building, run

    python3 -c 'import merchant as m; print(m.transition(m.STEPS[3], m.STEPS[4], m.TIPS[4], {}))'

## Reading the results

| Stage | Received | Confirmed | Paid |
|---|---:|---:|---|
| First credit | 60 | 0 | No |
| Second credit | 100 | 60 | No |
| Next block | 100 | 100 | Yes |
| Two blocks removed, one empty replacement | 60 | 60 | No |
| Same 40-unit output mined again | 100 | 60 | No |
| Next block | 100 | 100 | Yes |

The same-height fork test separately moves the second credit one block later while keeping the total received at 100.

## Trust and recovery

- merchant.py supplies a fixed sequence of trusted synthetic tip hashes. Each hash covers canonical JSON with the parent, height, chain, tag and complete outputs. The consumer checks genesis, recomputes every hash, requires contiguous Blood Indexer decisions, and checks the selected tip. These pins simulate a trusted chain source. They do not establish real consensus or prove which live branch is canonical.
- update is the entry point for checkpointed processing. Under a SQLite write transaction it checks the saved revision and tip, reconstructs prior output identities from the immutable fixture history, and accepts only replay or the next revision. The crash test exits a subprocess with code 73 after writing the fork checkpoint but before committing. The parent opens a new connection, replays the prior snapshot and retries the fork. Only revision and tip persist. A real source would need durable history and its own authenticated chain selection.
- transition finds the common prefix, drops the orphaned suffix and rebuilds observations from the verified path. Every row carries its inclusion height, block hash and snapshot tip. A chain, transaction ID and output index identify an output. Repeating it on one path fails even across blocks. A changed address or amount fails even after orphaning. Identical re-inclusion on the new path counts once.
- app/main.blood imports both workspace dependencies. It calls blood_indexer.classify, derives confirmations from tip and inclusion heights, and calls blood_pay.evaluate for all totals and paid status. The internal command-line bridge assumes verified inputs from the host. Never accept raw bridge calls as payment evidence. This tiny fixture uses full replay and bounded paths, with no production throughput or durability claims.

## Vendored sources

The workspace includes lib.blood, package.blood and MIT license files from both repositories. The consumer is a separate package. No changes to the library logic.

- [Blood Pay at add018e](https://github.com/SamiAhmed7777/blood-pay/tree/add018e48d807f9416ca6e9fd6a0f79d6669cc74)
- [Blood Indexer at e11f9e6](https://github.com/SamiAhmed7777/blood-indexer/tree/e11f9e62c3bb35745fc2cb0a57fac275ea8bf531)

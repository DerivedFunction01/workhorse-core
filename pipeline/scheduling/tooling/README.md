# Tooling layer — live checks

The home for genuinely live-requiring checks in the
scheduling package: checks that reach a live socket, a
network, credentials, or operator state, and so can
never join the gate suite. The gate suite (`tests/`,
run by the package's check leg) is offline and isolated
by construction; this layer stands beside it, never
inside it, so gate collection can never see a live
check — the form follows the venue package's tooling
layer.

Each live check is enumerated in `tooling.json` as one
entry of the form `{id, module, reach, job}`: the
check's id, its module in this package, the live surface
it reaches for, and its run form. A check runs on its
own terms — here, the module run directly from
`pipeline/scheduling`, its exit code its verdict —
never as an ad-hoc skip or a silent drop in the offline
suite.

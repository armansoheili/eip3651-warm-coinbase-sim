# eip3651-warm-coinbase-sim

A small pure-Python simulator for **EIP-3651: Warm COINBASE** (Shanghai).

## Background

EIP-2929 (Berlin) split account access into two prices: the first touch
of an address in a transaction is *cold* (2,600 gas) and later touches
are *warm* (100 gas). Contracts that pay the block builder — MEV
searchers tipping the coinbase are the classic case — paid that cold
price in every transaction, even though the protocol itself settles
rewards and priority fees to the coinbase.

EIP-3651 adds the coinbase address to the transaction's
accessed-addresses set before execution starts, so the first access to
it is already warm. The saving is exactly 2,500 gas in any transaction
that touches the coinbase at least once, and zero otherwise.

## What's here

`eip3651.py` models the per-transaction accessed set:

- `TransactionAccess(coinbase, warm_coinbase=True)` — one transaction's
  accessed-addresses set, with `access()`, `access_many()`, `is_warm()`,
  running `total_gas` / cold / warm counters, and `coinbase_saving()`.
  Pass `warm_coinbase=False` for pre-Shanghai rules.
- `simulate(addresses, coinbase, warm_coinbase=True)` — summarise one
  access pattern as a dict.
- `compare(addresses, coinbase)` — legacy vs Shanghai gas for the same
  pattern, and the saving.
- `first_coinbase_access_cost()`, `saving_percent()` (96.15%),
  `max_block_saving(n)` — the arithmetic in one place.
- `ACCOUNT_ACCESS_OPCODES` / `is_account_access_opcode()` — the opcodes
  whose address operand pays the cold/warm price (`CALL`, `BALANCE`,
  `EXTCODEHASH`, `SELFDESTRUCT`, ...).

Addresses may be ints or hex strings; they are normalised to lowercase
`0x` + 40 hex chars.

## Run

```bash
python3 eip3651.py   # runs the doctests
```

No dependencies; Python 3.10+.

This is a teaching model, not a client: storage-slot warming,
precompiles, and the sender/recipient rules of EIP-2929 are out of
scope.

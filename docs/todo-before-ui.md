# To do before the UI

Work to finish before the first UI screen, in the order to do it. Work that can wait is in
[todo-later.md](todo-later.md).

Nothing here is decided. If an item changes a decided entry in [architecture.md](architecture.md), show the owner
a replacement entry and get a yes before you write code. Read
[Rules for every item](todo-later.md#rules-for-every-item) first. Delete an item when it is done. Delete this
document when it is empty.

## 1. Give invalid input an error type of its own

**What.** Raise an error that the core defines when the owner gives invalid input, and catch only that error in the
CLI.

**Why.** `cli.py` catches `ValueError` in three places and reports it as a mistake of the owner. A `ValueError` from a
bug in a service looks the same. D10 lets a driving adapter catch only errors that the core defines. The web adapter
would copy the problem and show bugs as invalid input.

**Details.**

- The three places are `_add_account`, `_alias` and `_add_category`.
- The invalid values are a name that `Account`, `Merchant` or `Category` rejects, and a blank alias.
- Convert the error in the service, and only around the step that checks the input of the owner. If the domain types
  raised the new error, invalid stored data would also look like a mistake of the owner.
- The domain types keep `ValueError` and their message pattern.

**Done when.** The messages and the exit code 2 are the same as before, and a test shows that the CLI does not catch
a `ValueError` from a bug in a service.

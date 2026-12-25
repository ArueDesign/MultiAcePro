// SPDX-License-Identifier: GPL-3.0-or-later
// Runs the printer's own screen program behind ours and shows its pages in full.
// Only its Home is replaced: while it stands there, our Home and Filament pages are seen.
#pragma once

namespace helix::mp::stock {

enum class Page { Control, Files, Settings, Messages, Head1, Head2, Head3, Head4 };

/// A firmware update may bring a program nobody tried with these pages. Then this process turns
/// into that program and the printer has its own screen. Call it first in main().
void yield_if_unknown(char** argv);

/// Starts the program once. Without it (other computers, tests) everything below does nothing.
void start();

/// True while it runs and has shown its Home, so its pages can be opened.
bool ready();

/// Opens one of its pages. While it prints only Control is there.
void open(Page p);

/// True while its print page stands behind ours; show_print() brings it back.
bool prints();
void show_print();

/// True while its picture covers ours.
bool on_top();

} // namespace helix::mp::stock

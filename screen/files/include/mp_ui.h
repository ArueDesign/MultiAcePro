// SPDX-License-Identifier: GPL-3.0-or-later
// MultiAce Pro look: our own pages on top of the stock panels.
#pragma once
#include <string>

namespace helix {
class Config;
struct ErrorEvent;
}

namespace helix::mp {

/// Registers <mp_page id="rail|home|filament|heat|more"/>. Call before the panels are built.
void register_pages();

/// True when the pages are in use (tiny landscape screen, HELIX_MP not 0).
bool enabled();

/// Sets a printer up that never ran this program: a U1, no questions, nothing sent anywhere.
void first_run(Config& config);

/// Brings the page with the running print to the front.
void show_print();

/// True while that page is the one on the screen.
bool print_shown();

/// Brings the filament page with the standing fault to the front.
void show_fault(const ErrorEvent& e);

/// "ACE 1, slot 3" for a slot of a feeder unit; empty for any other or with the stock look.
std::string slot_name(int slot);

} // namespace helix::mp

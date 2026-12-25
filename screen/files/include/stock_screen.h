// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <string>

namespace helix::mp {

/// @p cfg with `gui:` of its [components] section set to @p gui; empty when it has no such line.
std::string with_gui(const std::string& cfg, const std::string& gui);

/// Sets `gui: snapmaker` in the printer's extended config and restarts the printer.
/// The file is copied to <file>.before-stock-screen first. False with @p why on failure.
bool back_to_stock_screen(std::string* why);

} // namespace helix::mp

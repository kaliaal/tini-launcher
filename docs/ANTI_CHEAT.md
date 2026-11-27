# Anti-cheat and unsupported games

Some games can't run under Wine at all, and tini launcher says so up front
instead of letting a launch fail.

## Why

Games such as Valorant and League of Legends (Riot Vanguard) or Call of
Duty (RICOCHET) load a kernel driver and refuse to start without it. Wine
translates Windows API calls in user space; it has no Windows kernel to load
a driver into. Others, like Fortnite and Apex Legends, use anti-cheat that
*can* support Wine, but their publishers have chosen not to enable it.

Making these games start anyway would mean disguising the system from the
anti-cheat (faking CPU identifiers, Windows build numbers, and so on). That
breaks the games' terms of service, gets accounts banned, and is not
something this project does. Preset validation rejects CPU-identity
variables (`PROCESSOR_*`), and a user games file can't re-enable an
unsupported title.

The Windows version a preset sets through `winecfg` is a different thing:
it's the normal Wine compatibility switch, the same one winecfg offers every
user, for games that check the OS version before running.

## The list

`backend/data/unsupported.json` holds the titles. The GUI shows them only
when "Show unsupported" is ticked, with the reason. If a publisher enables
Wine support later, remove the entry and add a preset.

## Alternatives for those games

* Boot Camp on an Intel Mac
* Cloud gaming (GeForce NOW, Xbox Cloud Gaming) where the title is offered
* Official macOS or mobile versions where they exist

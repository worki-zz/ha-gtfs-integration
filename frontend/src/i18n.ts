// Texts of the card and its editor, in English and Hungarian.
import type { HomeAssistant } from "./types";

const EN = {
  updated_sec: "{n} sec ago",
  updated_min: "{n} min ago",
  updated_hour: "{n} h ago",
  not_updated_sec: "Not updated for {n} sec",
  not_updated_min: "Not updated for {n} min",
  not_updated_hour: "Not updated for {n} h",
  average_delay: "Avg. delay +{n} min",
  waiting: "Waiting for realtime data",
  departed: "Departed",
  platform_changed: "Platform changed",
  cancelled: "Cancelled",
  then: "then {time}",
  towards: "towards {headsign}",
  more: "Later",
  earlier: "Earlier",
  next_route: "Next route",
  on_board: "On board · {destination} at {time}",
  less: "Back to the default view",
  fast_on: "Fast refresh is on. Tap to stop it.",
  fast_off: "Start fast refresh",
  no_trains: "No more trains today.",
  no_entity: "Choose a route in the card settings.",
  not_a_route: "{entity} is not a GTFS Commute route.",
  problem_timetable_pending: "The timetable is still being downloaded.",
  problem_origin_not_found:
    'Departure station "{origin}" is not in the timetable. Edit the route on the integration page.',
  problem_destination_not_found:
    'Destination station "{destination}" is not in the timetable. Edit the route on the integration page.',
  problem_no_direct_trains: "No direct trains between these stations.",
  // Editor
  routes: "Routes",
  help_routes:
    "The first route is shown by default. Tap the card's icon for the next one, its title for the list.",
  add_route: "Add route",
  edit_route: "Title and colour",
  remove_route: "Remove",
  color: "Colour",
  follow_location: "Follow location",
  person: "Person",
  highlight_color: "On-board highlight",
  help_follow_location: "Show the route the person is approaching, waiting at or travelling on.",
  help_person: "Leave empty for the logged-in user.",
  help_highlight_color: "Background of the train the person is on.",
  entity: "Route",
  title: "Title",
  count: "Trains shown",
  hide_within: "Hide trains leaving within",
  past_minutes: "Earlier trains",
  fast_while_visible: "Fast refresh while visible",
  refresh_button: "Refresh button",
  compact: "Compact (next train only)",
  help_entity: "The Next departure sensor of a route.",
  help_title: "Leave empty for the name of the route's device.",
  help_past_minutes:
    "Each tap on Earlier shows the trains that left in this many more minutes (up to 12 hours). 0 hides the button.",
  help_fast_while_visible: "The card keeps fast refresh on while it is on screen.",
  help_refresh_button: "Top right button that starts or stops fast refresh.",
};

type Key = keyof typeof EN;

const HU: Record<Key, string> = {
  updated_sec: "{n} mp-e",
  updated_min: "{n} perce",
  updated_hour: "{n} órája",
  not_updated_sec: "Nem frissült {n} mp-e",
  not_updated_min: "Nem frissült {n} perce",
  not_updated_hour: "Nem frissült {n} órája",
  average_delay: "Átl. késés +{n} perc",
  waiting: "Valós idejű adatra vár",
  departed: "Elment",
  platform_changed: "Vágány változott",
  cancelled: "Törölve",
  then: "utána {time}",
  towards: "{headsign} felé",
  more: "Később",
  earlier: "Korábban",
  next_route: "Következő útvonal",
  on_board: "Vonaton · {destination} {time}",
  less: "Vissza az alap nézetre",
  fast_on: "Sűrű frissítés be. Koppints a leállításhoz.",
  fast_off: "Sűrű frissítés indítása",
  no_trains: "Ma már nincs több vonat.",
  no_entity: "Válassz útvonalat a kártya beállításaiban.",
  not_a_route: "{entity} nem GTFS Commute útvonal.",
  problem_timetable_pending: "A menetrend letöltése még tart.",
  problem_origin_not_found:
    "A(z) „{origin}” indulási állomás nincs a menetrendben. Szerkeszd az útvonalat az integráció oldalán.",
  problem_destination_not_found:
    "A(z) „{destination}” érkezési állomás nincs a menetrendben. Szerkeszd az útvonalat az integráció oldalán.",
  problem_no_direct_trains: "Nincs közvetlen vonat a két állomás között.",
  routes: "Útvonalak",
  help_routes:
    "Alapból az első útvonal látszik. A kártya ikonjára koppintva jön a következő, a címére koppintva a lista.",
  add_route: "Útvonal hozzáadása",
  edit_route: "Cím és szín",
  remove_route: "Eltávolítás",
  color: "Szín",
  follow_location: "Hely követése",
  person: "Személy",
  highlight_color: "Saját vonat kiemelése",
  help_follow_location:
    "Azt az útvonalat mutatja, amelyik állomásához a személy közeledik, ahol vár, vagy amelyiken utazik.",
  help_person: "Üresen a bejelentkezett felhasználó.",
  help_highlight_color: "Annak a vonatnak a háttere, amelyiken a személy ül.",
  entity: "Útvonal",
  title: "Cím",
  count: "Vonatok száma",
  hide_within: "Elrejtés, ha ennyin belül indul",
  past_minutes: "Korábbi vonatok",
  fast_while_visible: "Sűrű frissítés, amíg látszik",
  refresh_button: "Frissítés gomb",
  compact: "Kompakt (csak a következő vonat)",
  help_entity: "Egy útvonal Következő indulás szenzora.",
  help_title: "Üresen az útvonal eszközének neve.",
  help_past_minutes:
    "A Korábban gomb minden koppintása ennyi perccel korábbi vonatokat is mutat (legfeljebb 12 óráig). 0 elrejti a gombot.",
  help_fast_while_visible: "Amíg a kártya a képernyőn van, a sűrű frissítés bekapcsolva marad.",
  help_refresh_button: "Jobb felső gomb, ami indítja vagy leállítja a sűrű frissítést.",
};

export type TextKey = Key;

export function translator(hass?: HomeAssistant) {
  const language = hass?.locale?.language ?? hass?.language ?? "en";
  const table: Record<Key, string> = language.startsWith("hu") ? HU : EN;
  return (key: Key, values: Record<string, string | number> = {}): string =>
    (table[key] ?? key).replace(/\{(\w+)\}/g, (_match, name: string) => String(values[name] ?? ""));
}

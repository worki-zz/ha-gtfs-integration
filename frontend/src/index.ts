// The GTFS Commute dashboard card, loaded on every dashboard.
import { CARD_TYPE } from "./gtfs-commute-card";
import { VERSION } from "./version";

window.customCards ??= [];
window.customCards.push({
  type: CARD_TYPE,
  name: "GTFS Commute",
  description: "The next trains of a route, with delays and platforms.",
  preview: true,
  documentationURL: "https://github.com/worki-zz/ha-gtfs-integration",
});

console.info(`%c GTFS Commute card ${VERSION} `, "color: white; background: #03a9f4");

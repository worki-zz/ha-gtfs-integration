// Home Assistant loads its form elements on demand. The editor uses
// ha-form, which comes with the editors of the built-in cards, so it is
// loaded through the dashboard's own card helpers.

let editorElements: Promise<void> | undefined;

interface ConfigurableCard {
  getConfigElement?: () => Promise<HTMLElement>;
}

/** Load the form elements of the card editor. */
export function loadEditorElements(): Promise<void> {
  editorElements ??= (async () => {
    const helpers = await window.loadCardHelpers?.();
    if (!helpers) return;
    helpers.createCardElement({ type: "entities", entities: [] });
    await customElements.whenDefined("hui-entities-card");
    const card = customElements.get("hui-entities-card") as unknown as ConfigurableCard;
    await card.getConfigElement?.();
  })().catch(() => undefined);
  return editorElements;
}

/** One row in the model autocomplete: `value` is the OpenRouter id to save. */
export type ModelSearchOption = {
  value: string
  name: string
}

type CatalogModel = {
  id: string
  name: string
}

/**
 * Models to show in the autocomplete for `search`, capped at `limit`.
 * Matching is case-insensitive against both id and name.
 */
export function modelOptionsForSearch(
  models: readonly CatalogModel[],
  search: string,
  limit: number,
): ModelSearchOption[] {
  const needle = search.trim().toLowerCase()
  const filtered =
    needle === ''
      ? models
      : models.filter(
          (model) =>
            model.id.toLowerCase().includes(needle) || model.name.toLowerCase().includes(needle),
        )
  return filtered.slice(0, limit).map((model) => ({ value: model.id, name: model.name }))
}
// Display-only helpers. No arithmetic on money happens in the frontend: amounts
// are shown exactly as the backend returns them (canonical decimal strings).

export function formatMoney(amount, currency) {
  if (amount == null) return '—'
  return currency ? `${amount} ${currency}` : amount
}

export function formatDateTime(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

// Map backend field paths ("milestones.0.amount") to a lookup object.
export function fieldErrorMap(fields = []) {
  const map = {}
  for (const f of fields) {
    if (!map[f.field]) map[f.field] = f.message
  }
  return map
}

// Currencies the backend accepts (kept in sync with backend money.py; the
// backend remains the authority and rejects anything else).
export const CURRENCIES = [
  'USD', 'EUR', 'GBP', 'CAD', 'AUD', 'NZD', 'CHF', 'JPY', 'CNY', 'HKD', 'SGD', 'SEK', 'NOK', 'DKK',
  'PLN', 'CZK', 'HUF', 'ILS', 'MXN', 'BRL', 'MYR', 'PHP', 'THB', 'TWD',
]

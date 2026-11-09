import { ApiError, apiGet } from './client.js'

// Calls GET /api/health and checks the payload, so a proxy error page or an
// unrelated service on the same port is not mistaken for a healthy backend.
export async function getHealth(options) {
  const body = await apiGet('/api/health', options)
  if (body?.status !== 'ok' || body?.service !== 'ProofPay') {
    throw new ApiError('The service that answered is not a healthy ProofPay backend.')
  }
  return body
}

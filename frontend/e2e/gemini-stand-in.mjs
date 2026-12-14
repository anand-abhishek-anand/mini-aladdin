// Answers like Gemini's generateContent, with fixed behaviour: first ask for the VaR tool, then
// repeat the figure the tool returned. The browser test checks our side, not the model's writing.
import { createServer } from 'node:http'

createServer((request, response) => {
  if (request.method === 'GET') return response.end('ok')
  let body = ''
  request.on('data', (chunk) => (body += chunk))
  request.on('end', () => {
    const asked = JSON.parse(body)
    const last = asked.contents.at(-1).parts[0]
    const figure = /"var": "([^"]+)"/.exec(last.text ?? '')?.[1]
    let part = { text: `At 95% confidence the estimated one-day loss is ${figure}.` }
    if (asked.tools) {
      part = last.functionResponse
        ? { text: 'DONE' }
        : {
            functionCall: {
              name: 'calculate_value_at_risk',
              args: { confidence_percent: 95 },
              id: 'c1',
            },
          }
    }
    response.setHeader('content-type', 'application/json')
    response.end(
      JSON.stringify({
        candidates: [{ content: { role: 'model', parts: [part] }, finishReason: 'STOP' }],
      }),
    )
  })
}).listen(8011, '127.0.0.1')

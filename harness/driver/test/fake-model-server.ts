/** Standalone fake model for container end-to-end tests: bun test/fake-model-server.ts <host> <port> */
import { startFakeModel } from "./fake-model.ts"
const [hostname = "0.0.0.0", port = "18091"] = process.argv.slice(2)
const model = startFakeModel({ hostname, port: Number(port) })
console.log(`fake model listening on ${hostname}:${port}`)
setInterval(() => console.log(`requests=${model.requests}`), 10_000)

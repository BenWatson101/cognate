import assert from "node:assert/strict"
import { writeFile } from "node:fs/promises"
import { Cognate } from "./.opencode/plugins/cognate.js"

const worktree = process.cwd()
const plugin = await Cognate({ worktree })
const sessionID = "ses_adapter"
const ctx = { sessionID, worktree, agent: "architect-partner" }
const topic = "canvas"
let number = 0
async function user(text) {
  const message = { id: "msg_" + ++number, agent: ctx.agent, role: "user" }
  const parts = [
    { type: "text", text: "Let's do that.", synthetic: true },
    { type: "text", text: "Let's do that.", ignored: true },
    { type: "text", text },
  ]
  await plugin["chat.message"]({ sessionID }, { message, parts })
}
const note = (kind, summary, sentence) => plugin.tool.cognate_note.execute({ topic, kind, summary, sentence }, ctx)
const attach = () => plugin.tool.cognate_attach.execute({ topic, files: ["canvas.txt"] }, ctx)
const recall = async () => JSON.parse(await plugin.tool.cognate_recall.execute({}, ctx)).topics

await user("What if we supported cutouts? PRIVATE-MARKER")
await note("explore", "Support cutouts")
await note("propose", "Subtract a rectangle")
await assert.rejects(attach)
await user("> Let's do that.\n```\nLet's do that.\n```\nYeah, that makes sense.")
await assert.rejects(note("approve", "Adopt cutouts"), /ambiguous/)
assert.equal((await recall())[0].status, "proposed")
ctx.agent = "implementer"
await user("PRIVATE-MARKER. Yeah, let's do that.")
await note("approve", "Adopt cutouts", 2)
assert.equal((await recall())[0].status, "approved")
await writeFile("canvas.txt", "cutout")
await attach()
await plugin.event({ event: { type: "session.idle", properties: { sessionID } } })
await assert.rejects(recall)
for (const agent of ["classmate", "builder", "architecture-partner", "vibe-coder", "implementer-worker", "other"]) {
  ctx.agent = agent
  await user("Let's do that.")
  await assert.rejects(recall)
}

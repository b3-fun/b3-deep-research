import { Search, BookOpen, Quote } from "lucide-react"

export const guide = {
  repo: "b3-deep-research",
  title: "Deep Research",
  summary: "Follow a research question from sources to a cited report.",
  action: "Open Deep Research",
  steps: [
    { icon: Search, title: "Choose a question", text: "Open a sample report or ask your own question and choose sources." },
    { icon: BookOpen, title: "Read alongside a source", text: "Select a numbered citation to open the evidence beside the claim." },
    { icon: Quote, title: "Keep the references", text: "Check that the source supports the claim, then copy the passage with its links." },
  ],
}

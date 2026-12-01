import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ChatPage } from "../pages/ChatPage";
import { useRepoStore } from "../store/useRepoStore";
import { makeSampleRepo, resetRepoStore } from "../test/testFixtures";

function makeSseStream(events: unknown[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const ev of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(ev)}\n\n`));
      }
      controller.close();
    },
  });
}

describe("ChatPage, Streaming Responses, and Citation Navigation", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    resetRepoStore(makeSampleRepo());
  });

  it("submits question, streams incremental SSE chunks, and navigates on citation click", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        makeSseStream([
          { type: "status", stage: "classify_query", message: "Classifying question..." },
          { type: "delta", content: "Authentication uses " },
          { type: "delta", content: "`verify_jwt` in `app/auth/jwt.py`." },
          {
            type: "done",
            repository_id: "acme/repomind",
            conversation_id: "conv-1",
            category: "CODE_QA",
            verification_status: "verified",
            citations: [
              {
                chunk_id: "c1",
                file_path: "app/auth/jwt.py",
                language: "Python",
                start_line: 1,
                end_line: 10,
                cited_in_answer: true,
              },
            ],
            answer: "Authentication uses `verify_jwt` in `app/auth/jwt.py`.",
          },
        ]),
        { status: 200, headers: { "Content-Type": "text/event-stream" } }
      )
    );

    render(
      <MemoryRouter initialEntries={["/chat"]}>
        <Routes>
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/explorer" element={<div>Explorer Destination</div>} />
        </Routes>
      </MemoryRouter>
    );

    const textarea = screen.getByPlaceholderText(/Ask about acme\/repomind/i);
    await user.type(textarea, "How does authentication work?");
    await user.click(screen.getByRole("button", { name: /Send/i }));

    await waitFor(() => {
      expect(screen.getByText("Verified Citations")).toBeInTheDocument();
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByText("verify_jwt")).toBeInTheDocument();

    const citationBtn = screen.getByRole("button", {
      name: /app\/auth\/jwt\.py:1-10/i,
    });
    await user.click(citationBtn);

    expect(await screen.findByText("Explorer Destination")).toBeInTheDocument();
    expect(useRepoStore.getState().selectedFilePath).toBe("app/auth/jwt.py");
  });

  it("supports creating and clearing conversations and displays API errors", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          success: false,
          error: { code: "NOT_FOUND", message: "Repository not indexed yet." },
        }),
        { status: 404, headers: { "Content-Type": "application/json" } }
      )
    );

    render(
      <MemoryRouter>
        <ChatPage />
      </MemoryRouter>
    );

    await user.click(screen.getByRole("button", { name: /New Chat/i }));
    await user.click(
      screen.getByRole("button", { name: "Explain the project architecture." })
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Repository not indexed yet."
    );

    await user.click(screen.getByRole("button", { name: /Clear/i }));
    expect(screen.getByText(/Ask RepoMind about repomind/i)).toBeInTheDocument();
  });
});

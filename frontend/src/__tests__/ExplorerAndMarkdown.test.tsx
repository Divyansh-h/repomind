import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MarkdownRenderer } from "../components/chat/MarkdownRenderer";
import { ExplorerPage } from "../pages/ExplorerPage";
import * as repositoryApi from "../services/repositoryApi";
import { makeSampleRepo, resetRepoStore } from "../test/testFixtures";

vi.mock("../services/repositoryApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/repositoryApi")>();
  return {
    ...actual,
    fetchRepositoryFileContent: vi.fn(),
  };
});

describe("ExplorerPage and MarkdownRenderer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetRepoStore(makeSampleRepo());
  });

  it("renders hierarchical tree, filters files, and loads selected file content", async () => {
    const user = userEvent.setup();
    vi.mocked(repositoryApi.fetchRepositoryFileContent).mockImplementation(
      async (_owner, _repo, path) => ({
        owner: "acme",
        repository: "repomind",
        branch: "main",
        path,
        directory: "app",
        name: path.split("/").pop() ?? path,
        extension: ".py",
        language: "Python",
        size: 42,
        content: `def loaded():\n    return "${path}"\n`,
      })
    );

    render(
      <MemoryRouter>
        <ExplorerPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(repositoryApi.fetchRepositoryFileContent).toHaveBeenCalledWith(
        "acme",
        "repomind",
        "app/main.py",
        "main"
      );
    });

    // Search filters tree
    const searchInput = screen.getByPlaceholderText("Search files or language...");
    await user.type(searchInput, "jwt");
    expect(screen.getByRole("button", { name: /jwt\.py/i })).toBeInTheDocument();

    // Selecting jwt.py loads its content from backend API
    await user.click(screen.getByRole("button", { name: /jwt\.py/i }));
    await waitFor(() => {
      expect(repositoryApi.fetchRepositoryFileContent).toHaveBeenCalledWith(
        "acme",
        "repomind",
        "app/auth/jwt.py",
        "main"
      );
    });
  });

  it("displays error state with retry when file loading fails", async () => {
    const user = userEvent.setup();
    vi.mocked(repositoryApi.fetchRepositoryFileContent)
      .mockRejectedValueOnce(new Error("File not found in repository"))
      .mockResolvedValueOnce({
        owner: "acme",
        repository: "repomind",
        branch: "main",
        path: "app/main.py",
        directory: "app",
        name: "main.py",
        extension: ".py",
        language: "Python",
        size: 20,
        content: "print('recovered')\n",
      });

    render(
      <MemoryRouter>
        <ExplorerPage />
      </MemoryRouter>
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "File not found in repository"
    );

    await user.click(screen.getByRole("button", { name: /Retry/i }));
    await waitFor(() => {
      expect(repositoryApi.fetchRepositoryFileContent).toHaveBeenCalledTimes(2);
    });
  });

  it("renders Markdown headings, lists, and code blocks with copy functionality", async () => {
    const user = userEvent.setup();
    const md = "## Auth Overview\n\n- Uses `JWT`\n\n```python\ndef verify():\n    return True\n```";

    render(<MarkdownRenderer content={md} />);

    expect(screen.getByRole("heading", { name: "Auth Overview" })).toBeInTheDocument();
    expect(screen.getByText("JWT")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Copy/i }));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
  });
});

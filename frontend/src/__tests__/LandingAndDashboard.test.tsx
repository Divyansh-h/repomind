import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DashboardPage } from "../pages/DashboardPage";
import { LandingPage } from "../pages/LandingPage";
import * as repositoryApi from "../services/repositoryApi";
import { useRepoStore } from "../store/useRepoStore";
import { makeSampleRepo, resetRepoStore } from "../test/testFixtures";

vi.mock("../services/repositoryApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/repositoryApi")>();
  return {
    ...actual,
    validateAndAnalyzeRepository: vi.fn(),
    fetchRepositoryMetadata: vi.fn(),
    fetchRepositoryTree: vi.fn(),
  };
});

describe("LandingPage and DashboardPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetRepoStore();
  });

  it("renders landing page sections and validates invalid GitHub URLs", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(
      screen.getByRole("heading", { name: "Understand Any GitHub Repository with AI." })
    ).toBeInTheDocument();
    expect(screen.getByText("Codebase Q&A")).toBeInTheDocument();
    expect(screen.getByText("Architecture Analysis")).toBeInTheDocument();
    expect(screen.getByText("Bug Detection")).toBeInTheDocument();
    expect(screen.getByText("Dependency Analysis")).toBeInTheDocument();
    expect(screen.getByText("Documentation Generation")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "How It Works" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Technology Stack" })).toBeInTheDocument();

    const input = screen.getByLabelText("GitHub Repository URL");
    await user.clear(input);
    await user.type(input, "https://gitlab.com/not/github");
    await user.click(screen.getByRole("button", { name: /Analyze Repository/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /valid GitHub repository URL/i
    );
  });

  it("submits valid GitHub URL and renders repository dashboard metadata and tree", async () => {
    const user = userEvent.setup();
    const sampleRepo = makeSampleRepo();
    vi.mocked(repositoryApi.validateAndAnalyzeRepository).mockResolvedValue(sampleRepo);

    render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    );

    await user.click(screen.getByRole("button", { name: "vercel/ai" }));
    expect(screen.getByLabelText("GitHub Repository URL")).toHaveValue(
      "https://github.com/vercel/ai"
    );

    await user.click(screen.getByRole("button", { name: /Analyze Repository/i }));

    await waitFor(() => {
      expect(screen.getByText("Total Files")).toBeInTheDocument();
    });

    expect(screen.getByRole("heading", { name: "repomind" })).toBeInTheDocument();
    expect(screen.getByText("acme")).toBeInTheDocument();
    expect(screen.getByText("1,540")).toBeInTheDocument();
    expect(screen.getByText("210")).toBeInTheDocument();
    expect(screen.getByText("Language Distribution")).toBeInTheDocument();
    expect(screen.getByText("Repository Structure")).toBeInTheDocument();
  });

  it("renders dashboard loading skeleton and error banner states", () => {
    resetRepoStore(makeSampleRepo());
    useRepoStore.setState({ isAnalyzing: true });

    const { rerender } = render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    );
    expect(screen.getByLabelText("Loading repository dashboard")).toBeInTheDocument();

    useRepoStore.setState({
      isAnalyzing: false,
      dashboardError: "Failed to sync repository metadata.",
    });
    rerender(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Failed to sync repository metadata."
    );
  });
});

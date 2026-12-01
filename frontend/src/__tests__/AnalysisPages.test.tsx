import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ArchitecturePage } from "../pages/ArchitecturePage";
import { BugAnalysisPage } from "../pages/BugAnalysisPage";
import { DependencyAnalysisPage } from "../pages/DependencyAnalysisPage";
import { DocumentationPage } from "../pages/DocumentationPage";
import * as repositoryApi from "../services/repositoryApi";
import { makeSampleRepo, resetRepoStore } from "../test/testFixtures";

vi.mock("@xyflow/react", () => ({
  ReactFlow: ({ nodes, onNodeClick }: { nodes: Array<{ id: string; data: { label: unknown } }>; onNodeClick?: (e: unknown, n: { id: string }) => void }) => (
    <div data-testid="react-flow-mock">
      {nodes.map((n) => (
        <button key={n.id} type="button" onClick={() => onNodeClick?.({}, n)}>
          Node: {n.id}
        </button>
      ))}
    </div>
  ),
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  MarkerType: { ArrowClosed: "arrowclosed" },
}));

vi.mock("../services/repositoryApi", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../services/repositoryApi")>();
  return {
    ...actual,
    fetchArchitectureAnalysis: vi.fn(),
    fetchBugAnalysis: vi.fn(),
    fetchDependencyAnalysis: vi.fn(),
    generateRepositoryDocumentation: vi.fn(),
  };
});

describe("Architecture, Bug, Dependency, and Documentation Pages", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetRepoStore(makeSampleRepo());
  });

  it("renders ArchitecturePage diagram and allows clicking component nodes to view files", async () => {
    const user = userEvent.setup();
    vi.mocked(repositoryApi.fetchArchitectureAnalysis).mockResolvedValue({
      owner: "acme",
      repository: "repomind",
      architecture_overview: "Layered FastAPI architecture.",
      major_components: [
        {
          name: "API Router",
          layer: "api",
          responsibility: "Handles HTTP endpoints",
          file_paths: ["app/main.py"],
        },
        {
          name: "Auth Service",
          layer: "service",
          responsibility: "Validates JWT tokens",
          file_paths: ["app/auth/jwt.py"],
        },
      ],
      important_file_references: ["app/main.py"],
      execution_flow: "Client -> API Router -> Auth Service",
      architectural_observations: [],
      entry_points: ["app/main.py"],
      detected_layers: ["api", "service"],
      dependencies_summary: [],
      citations: [],
    });

    render(
      <MemoryRouter initialEntries={["/architecture"]}>
        <Routes>
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="/explorer" element={<div>Explorer Page</div>} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText("Layered FastAPI architecture.")).toBeInTheDocument();
    expect(screen.getByTestId("react-flow-mock")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Node: Auth Service" }));
    const fileBtn = await screen.findByRole("button", { name: /app\/auth\/jwt\.py/i });
    await user.click(fileBtn);
    expect(await screen.findByText("Explorer Page")).toBeInTheDocument();
  });

  it("renders BugAnalysisPage with severity filters and confirmed vs possible_risk badges", async () => {
    const user = userEvent.setup();
    vi.mocked(repositoryApi.fetchBugAnalysis).mockResolvedValue({
      owner: "acme",
      repository: "repomind",
      summary: "Found 2 findings.",
      disclaimer: "Static AI-assisted analysis only.",
      findings: [
        {
          title: "Missing timeout",
          description: "HTTP call has no timeout.",
          severity: "high",
          category: "error_handling",
          confidence: "confirmed",
          affected_file: "app/main.py",
          start_line: 10,
          end_line: 12,
          evidence: "httpx.get(url)",
          suggested_fix: "Add timeout=10.0",
        },
        {
          title: "Possible null deref",
          description: "Token may be None.",
          severity: "medium",
          category: "null_reference",
          confidence: "possible_risk",
          affected_file: "app/auth/jwt.py",
          start_line: 4,
          end_line: 6,
          evidence: "token.strip()",
          suggested_fix: "Check if token is None",
        },
      ],
      confirmed_count: 1,
      possible_risk_count: 1,
      insufficient_context: false,
      citations: [],
    });

    render(
      <MemoryRouter>
        <BugAnalysisPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("Missing timeout")).toBeInTheDocument();
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
    expect(screen.getByText("Possible Risk")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Medium/i }));
    expect(screen.queryByText("Missing timeout")).not.toBeInTheDocument();
    expect(screen.getByText("Possible null deref")).toBeInTheDocument();
  });

  it("renders DependencyAnalysisPage with prod/dev filter and uncertain version highlight", async () => {
    const user = userEvent.setup();
    vi.mocked(repositoryApi.fetchDependencyAnalysis).mockResolvedValue({
      owner: "acme",
      repository: "repomind",
      manifest_files: ["pyproject.toml"],
      total_dependencies: 2,
      direct_count: 1,
      dev_count: 1,
      dependencies: [
        {
          name: "fastapi",
          version: ">=0.115.0",
          ecosystem: "python",
          source_file: "pyproject.toml",
          is_dev: false,
          is_framework: true,
          category: "web_framework",
          purpose: "Web API framework",
        },
        {
          name: "pytest",
          version: null,
          ecosystem: "python",
          source_file: "pyproject.toml",
          is_dev: true,
          is_framework: false,
          category: "testing",
          purpose: "Test runner",
        },
      ],
      major_frameworks: [],
      grouped_by_category: { web_framework: ["fastapi"], testing: ["pytest"] },
      duplicates: [],
      outdated_check_available: false,
      outdated_note: "Outdated checks skipped offline.",
      citations: [],
    });

    render(
      <MemoryRouter>
        <DependencyAnalysisPage />
      </MemoryRouter>
    );

    expect(await screen.findByText("fastapi")).toBeInTheDocument();
    expect(screen.getByText("Version unspecified")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Development \(1\)/i }));
    expect(screen.queryByText("fastapi")).not.toBeInTheDocument();
    expect(screen.getByText("pytest")).toBeInTheDocument();
  });

  it("renders DocumentationPage, generates Markdown docs, and copies output", async () => {
    const user = userEvent.setup();
    vi.mocked(repositoryApi.generateRepositoryDocumentation).mockResolvedValue({
      report: {
        owner: "acme",
        repository: "repomind",
        target_name: "create_app",
        overview: "Creates the FastAPI app.",
        parameters: [],
        return_value: "FastAPI",
        internal_logic: "Registers routes.",
        exceptions_and_side_effects: [],
        usage_example: "app = create_app()",
        source_references: ["app/main.py"],
        citations: [],
        insufficient_context: false,
      },
      markdown: "## `create_app` Documentation\n\nCreates the FastAPI app.",
    });

    render(
      <MemoryRouter>
        <DocumentationPage />
      </MemoryRouter>
    );

    await user.type(screen.getByLabelText(/Function or Class/i), "create_app");
    await user.click(screen.getByRole("button", { name: /Generate Docs/i }));

    await waitFor(() => {
      expect(screen.getByText("Creates the FastAPI app.")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Copy Markdown/i }));
    expect(await screen.findByText("Copied Markdown")).toBeInTheDocument();
  });
});

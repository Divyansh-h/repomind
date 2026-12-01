import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppLayout } from "./components/layout/AppLayout";
import { ArchitecturePage } from "./pages/ArchitecturePage";
import { BugAnalysisPage } from "./pages/BugAnalysisPage";
import { ChatPage } from "./pages/ChatPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DependencyAnalysisPage } from "./pages/DependencyAnalysisPage";
import { DocumentationPage } from "./pages/DocumentationPage";
import { ExplorerPage } from "./pages/ExplorerPage";
import { HistoryPage } from "./pages/HistoryPage";
import { LandingPage } from "./pages/LandingPage";

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route element={<AppLayout />}>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/explorer" element={<ExplorerPage />} />
          <Route path="/chat" element={<ChatPage />} />
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="/bugs" element={<BugAnalysisPage />} />
          <Route path="/dependencies" element={<DependencyAnalysisPage />} />
          <Route path="/documentation" element={<DocumentationPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

export default App;

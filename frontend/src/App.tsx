import { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppShellTemplate } from './components/templates/AppShellTemplate';
import { ApprovalsPage } from './pages/ApprovalsPage';
import { AuditPage } from './pages/AuditPage';
import { CalendarPage } from './pages/CalendarPage';
import { ChatPage } from './pages/ChatPage';
import { ConnectPage } from './pages/ConnectPage';
import { DocumentsPage } from './pages/DocumentsPage';
import { FilesPage } from './pages/FilesPage';
import { JobsPage } from './pages/JobsPage';
import { MemoryPage } from './pages/MemoryPage';
import { ModelsPage } from './pages/ModelsPage';
import { NotesPage } from './pages/NotesPage';
import { PlaceholderPage } from './pages/PlaceholderPage';
import { RulesPage } from './pages/RulesPage';
import { RunsPage } from './pages/RunsPage';
import { SettingsPage } from './pages/SettingsPage';
import { TasksPage } from './pages/TasksPage';
import { useAppSelector } from './store';

function ThemeController() {
  const theme = useAppSelector((s) => s.connection.theme);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === 'system') {
      const dark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      root.setAttribute('data-theme', dark ? 'dark' : 'light');
    } else {
      root.setAttribute('data-theme', theme);
    }
  }, [theme]);

  return null;
}

function ProtectedShell() {
  const token = useAppSelector((s) => s.connection.token);
  if (!token) {
    return <Navigate to="/connect" replace />;
  }

  return (
    <AppShellTemplate>
      <Routes>
        <Route path="/" element={<Navigate to="/settings" replace />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/tasks" element={<TasksPage />} />
        <Route path="/notes" element={<NotesPage />} />
        <Route path="/calendar" element={<CalendarPage />} />
        <Route path="/files" element={<FilesPage />} />
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/models" element={<ModelsPage />} />
        <Route path="/documents" element={<DocumentsPage />} />
        <Route path="/runs" element={<RunsPage />} />
        <Route path="/memory" element={<MemoryPage />} />
        <Route path="/approvals" element={<ApprovalsPage />} />
        <Route path="/rules" element={<RulesPage />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/assistants" element={<PlaceholderPage title="Assistants & Plug-ins" milestone="M9" />} />
        <Route path="/workflows" element={<PlaceholderPage title="Workflow Builder" milestone="M9" />} />
        <Route path="/usage" element={<PlaceholderPage title="Usage, Cost & Quality" milestone="M10" />} />
        <Route path="*" element={<Navigate to="/settings" replace />} />
      </Routes>
    </AppShellTemplate>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <ThemeController />
      <Routes>
        <Route path="/connect" element={<ConnectPage />} />
        <Route path="/*" element={<ProtectedShell />} />
      </Routes>
    </BrowserRouter>
  );
}

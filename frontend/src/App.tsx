import { Navigate, Route, Routes } from "react-router";
import { GuestOnly, RequireAuth } from "./auth/RequireAuth";
import { FactsPage } from "./pages/FactsPage";
import { GamePage } from "./pages/GamePage";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { SettingsPage } from "./pages/SettingsPage";
import { StyleguidePage } from "./pages/StyleguidePage";
import { WorldCreatePage, WorldEditPage } from "./pages/WorldCreatePage";

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
      <Route path="/register" element={<GuestOnly><RegisterPage /></GuestOnly>} />
      <Route path="/" element={<RequireAuth><HomePage /></RequireAuth>} />
      <Route path="/worlds/new" element={<RequireAuth><WorldCreatePage /></RequireAuth>} />
      <Route path="/worlds/:worldId/edit" element={<RequireAuth><WorldEditPage /></RequireAuth>} />
      <Route path="/worlds/:worldId/play" element={<RequireAuth><GamePage /></RequireAuth>} />
      <Route path="/worlds/:worldId/facts" element={<RequireAuth><FactsPage /></RequireAuth>} />
      <Route path="/settings" element={<RequireAuth><SettingsPage /></RequireAuth>} />
      <Route path="/styleguide" element={<StyleguidePage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

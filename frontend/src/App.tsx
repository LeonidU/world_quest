import { Navigate, Route, Routes } from "react-router";
import { GuestOnly, RequireAuth } from "./auth/RequireAuth";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { StyleguidePage } from "./pages/StyleguidePage";

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
      <Route path="/register" element={<GuestOnly><RegisterPage /></GuestOnly>} />
      <Route path="/" element={<RequireAuth><HomePage /></RequireAuth>} />
      <Route path="/styleguide" element={<StyleguidePage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

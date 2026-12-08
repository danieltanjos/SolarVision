import { Suspense, lazy } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import AppShell from "./components/AppShell";
import AdminRoute from "./components/AdminRoute";
import LimiteDeErro from "./components/LimiteDeErro";
import ProtectedRoute from "./components/ProtectedRoute";
import RastreadorDeTelas from "./components/RastreadorDeTelas";
import { useAuth } from "./context/AuthContext";

const CadastroPage = lazy(() => import("./pages/CadastroPage"));
const CleaningPage = lazy(() => import("./pages/CleaningPage"));
const HomePage = lazy(() => import("./pages/HomePage"));
const LandingPage = lazy(() => import("./pages/LandingPage"));
const LoginPage = lazy(() => import("./pages/LoginPage"));
const MonitoringPage = lazy(() => import("./pages/MonitoringPage"));
const RegisterPage = lazy(() => import("./pages/RegisterPage"));
const RelatorioPage = lazy(() => import("./pages/RelatorioPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const UsoPlataformaPage = lazy(() => import("./pages/UsoPlataformaPage"));

function RouteFallback() {
  return (
    <div className="sv-route-fallback">
      <div className="spinner-border text-primary" role="status" />
    </div>
  );
}

function LazyPage({ children }) {
  return <Suspense fallback={<RouteFallback />}>{children}</Suspense>;
}

// Quem já entrou vai direto para o app; visitante vê a landing page.
function Landing() {
  const { isAuthenticated } = useAuth();
  if (isAuthenticated) return <Navigate to="/app/home" replace />;
  return (
    <LazyPage>
      <LandingPage />
    </LazyPage>
  );
}

export default function App() {
  return (
    <>
    <RastreadorDeTelas />
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route
        path="/login"
        element={(
          <LazyPage>
            <LoginPage />
          </LazyPage>
        )}
      />
      <Route
        path="/register"
        element={(
          <LazyPage>
            <RegisterPage />
          </LazyPage>
        )}
      />

      <Route
        path="/app"
        element={(
          <ProtectedRoute>
            <AppShell />
          </ProtectedRoute>
        )}
      >
        <Route index element={<Navigate to="/app/home" replace />} />
        <Route
          path="home"
          element={(
            <LazyPage>
              <HomePage />
            </LazyPage>
          )}
        />
        <Route
          path="limpeza"
          element={(
            <LazyPage>
              <CleaningPage />
            </LazyPage>
          )}
        />
        <Route
          path="monitoramento"
          element={(
            <LazyPage>
              <MonitoringPage />
            </LazyPage>
          )}
        />
        <Route
          path="relatorio"
          element={(
            <LazyPage>
              <RelatorioPage />
            </LazyPage>
          )}
        />
        <Route
          path="cadastro"
          element={(
            <LazyPage>
              <CadastroPage />
            </LazyPage>
          )}
        />
        <Route
          path="uso"
          element={(
            <AdminRoute>
              <LimiteDeErro mensagem="Não foi possível mostrar o uso da plataforma.">
                <LazyPage>
                  <UsoPlataformaPage />
                </LazyPage>
              </LimiteDeErro>
            </AdminRoute>
          )}
        />
        <Route
          path="configuracoes"
          element={(
            <LazyPage>
              <SettingsPage />
            </LazyPage>
          )}
        />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </>
  );
}

import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { AccountProvider } from "./context/AccountContext";
import { Home } from "./pages/Home";
import { Lobby } from "./pages/Lobby";
import { User } from "./pages/User";

export function App() {
  return (
    <AccountProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/lobby/:code" element={<Lobby />} />
            <Route path="/user" element={<User />} />
            <Route path="/user/*" element={<User />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
      </BrowserRouter>
    </AccountProvider>
  );
}

export default App;

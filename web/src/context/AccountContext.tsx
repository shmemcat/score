import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { AccountUser } from "../types";
import { accountLogin, accountLogout, fetchAccountSession } from "../lib/api";

interface AccountContextValue {
  user: AccountUser | null;
  loading: boolean;
  accountsAvailable: boolean;
  refresh: () => Promise<void>;
  login: (identifier: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AccountContext = createContext<AccountContextValue>({
  user: null,
  loading: true,
  accountsAvailable: false,
  refresh: async () => {},
  login: async () => {},
  logout: async () => {},
});

export function AccountProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AccountUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [accountsAvailable, setAccountsAvailable] = useState(false);

  const refresh = useCallback(async () => {
    const session = await fetchAccountSession();
    if (session === null) {
      setAccountsAvailable(false);
      setUser(null);
    } else {
      setAccountsAvailable(true);
      setUser(session.user);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(async (identifier: string, password: string) => {
    const res = await accountLogin(identifier, password);
    setAccountsAvailable(true);
    setUser(res.user);
  }, []);

  const logout = useCallback(async () => {
    await accountLogout();
    setUser(null);
  }, []);

  return (
    <AccountContext.Provider
      value={{ user, loading, accountsAvailable, refresh, login, logout }}
    >
      {children}
    </AccountContext.Provider>
  );
}

export function useAccount(): AccountContextValue {
  return useContext(AccountContext);
}

"use client";
import { createContext } from "react";
export const PanelContext = createContext<{
  host: HTMLDivElement | null;
  setEditing: (editing: boolean) => void;
} | null>(null);

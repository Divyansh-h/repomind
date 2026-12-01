import { useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Folder,
  FolderOpen,
  Sparkles,
} from "lucide-react";
import type { TreeFileItem } from "../../types/repomind";
import { getFileIcon } from "./fileIcons";

export interface FileTreeNode {
  name: string;
  path: string;
  type: "folder" | "file";
  file?: TreeFileItem;
  children: FileTreeNode[];
}

function buildFileTree(files: TreeFileItem[]): FileTreeNode[] {
  const root: FileTreeNode = {
    name: "",
    path: "",
    type: "folder",
    children: [],
  };

  const folderMap = new Map<string, FileTreeNode>();
  folderMap.set("", root);

  for (const file of files) {
    const parts = file.path.split("/").filter(Boolean);
    let currentPath = "";
    let parent = root;

    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      const isFile = i === parts.length - 1;
      currentPath = currentPath ? `${currentPath}/${part}` : part;

      if (isFile) {
        parent.children.push({
          name: part,
          path: file.path,
          type: "file",
          file,
          children: [],
        });
      } else {
        let folderNode = folderMap.get(currentPath);
        if (!folderNode) {
          folderNode = {
            name: part,
            path: currentPath,
            type: "folder",
            children: [],
          };
          folderMap.set(currentPath, folderNode);
          parent.children.push(folderNode);
        }
        parent = folderNode;
      }
    }
  }

  const sortNodes = (nodes: FileTreeNode[]) => {
    nodes.sort((a, b) => {
      if (a.type !== b.type) return a.type === "folder" ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    for (const node of nodes) {
      if (node.type === "folder") {
        sortNodes(node.children);
      }
    }
  };

  sortNodes(root.children);
  return root.children;
}

function collectFolderPaths(nodes: FileTreeNode[]): string[] {
  const paths: string[] = [];
  for (const node of nodes) {
    if (node.type === "folder") {
      paths.push(node.path);
      paths.push(...collectFolderPaths(node.children));
    }
  }
  return paths;
}

interface FileTreeSidebarProps {
  files: TreeFileItem[];
  selectedFilePath: string | null;
  searchQuery: string;
  onSelectFile: (file: TreeFileItem) => void;
}

export function FileTreeSidebar({
  files,
  selectedFilePath,
  searchQuery,
  onSelectFile,
}: FileTreeSidebarProps) {
  const [expandedFolders, setExpandedFolders] = useState<Record<string, boolean>>({});

  const tree = useMemo(() => buildFileTree(files), [files]);
  const allFolderPaths = useMemo(() => collectFolderPaths(tree), [tree]);

  const isSearching = searchQuery.trim().length > 0;

  const isExpanded = (folderPath: string, depth: number): boolean => {
    if (isSearching) return true;
    if (folderPath in expandedFolders) {
      return expandedFolders[folderPath];
    }
    // Auto-expand top-level folders by default for fast orientation
    return depth === 0;
  };

  const toggleFolder = (folderPath: string, depth: number) => {
    setExpandedFolders((prev) => ({
      ...prev,
      [folderPath]: !(folderPath in prev ? prev[folderPath] : depth === 0),
    }));
  };

  const expandAll = () => {
    const next: Record<string, boolean> = {};
    for (const p of allFolderPaths) next[p] = true;
    setExpandedFolders(next);
  };

  const collapseAll = () => {
    const next: Record<string, boolean> = {};
    for (const p of allFolderPaths) next[p] = false;
    setExpandedFolders(next);
  };

  const renderNode = (node: FileTreeNode, depth: number) => {
    if (node.type === "folder") {
      const open = isExpanded(node.path, depth);
      return (
        <div key={`folder:${node.path}`}>
          <button
            type="button"
            onClick={() => toggleFolder(node.path, depth)}
            title={node.path}
            style={{ paddingLeft: `${depth * 14 + 8}px` }}
            className="flex w-full items-center gap-1.5 rounded-md py-1 pr-2 text-left text-xs text-zinc-300 transition-colors hover:bg-zinc-800/70 hover:text-zinc-100"
          >
            {open ? (
              <ChevronDown className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
            )}
            {open ? (
              <FolderOpen className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
            ) : (
              <Folder className="h-3.5 w-3.5 shrink-0 text-indigo-400/80" />
            )}
            <span className="truncate font-mono text-[12px] font-medium">
              {node.name}
            </span>
          </button>
          {open ? (
            <div>{node.children.map((child) => renderNode(child, depth + 1))}</div>
          ) : null}
        </div>
      );
    }

    const file = node.file!;
    const isSelected = selectedFilePath === file.path;
    const { icon: Icon, className: iconColor } = getFileIcon(file.name, file.extension);

    return (
      <button
        key={`file:${file.path}`}
        type="button"
        onClick={() => onSelectFile(file)}
        title={file.path}
        style={{ paddingLeft: `${depth * 14 + 22}px` }}
        className={`flex w-full items-center justify-between gap-2 rounded-md py-1 pr-2 text-left text-xs transition-colors ${
          isSelected
            ? "border-l-2 border-indigo-400 bg-indigo-500/15 text-indigo-100"
            : "border-l-2 border-transparent text-zinc-400 hover:bg-zinc-800/60 hover:text-zinc-100"
        }`}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <Icon className={`h-3.5 w-3.5 shrink-0 ${iconColor}`} />
          <span className="truncate font-mono text-[12px]">{file.name}</span>
        </span>
        {file.is_important ? (
          <Sparkles className="h-3 w-3 shrink-0 text-amber-400" />
        ) : null}
      </button>
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-zinc-800/80 px-3 py-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
          Explorer
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={expandAll}
            title="Expand all folders"
            className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <ChevronsUpDown className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={collapseAll}
            title="Collapse all folders"
            className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
          >
            <ChevronsDownUp className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-1.5">
        {tree.length === 0 ? (
          <p className="px-3 py-6 text-center text-xs text-zinc-500">
            No matching files found.
          </p>
        ) : (
          <div className="space-y-0.5">{tree.map((node) => renderNode(node, 0))}</div>
        )}
      </div>
    </div>
  );
}

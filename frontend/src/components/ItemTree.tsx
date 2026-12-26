import { File, Folder } from "lucide-react";
import { useMemo, useState } from "react";
import type { ResourceItem } from "../lib/api";
import { TagChips } from "./TagChips";

/**
 * Collapsible tree view of a multi-item resource (a repo or an ingested
 * directory). Folders can be tagged as a unit: the folder-level chips show
 * the tags every descendant shares, and saving applies the chosen set to
 * all files under that folder (a bulk edit over the same per-item tags —
 * there is no separate "folder tag" concept).
 */

interface TreeDir {
  name: string;
  path: string;
  dirs: TreeDir[];
  files: ResourceItem[];
}

function buildTree(items: ResourceItem[]): TreeDir {
  const root: TreeDir = { name: "", path: "", dirs: [], files: [] };
  for (const item of items) {
    const parts = item.path.split("/");
    let node = root;
    for (const part of parts.slice(0, -1)) {
      let child = node.dirs.find((d) => d.name === part);
      if (!child) {
        child = {
          name: part,
          path: node.path ? `${node.path}/${part}` : part,
          dirs: [],
          files: [],
        };
        node.dirs.push(child);
      }
      node = child;
    }
    node.files.push(item);
  }
  const sortTree = (node: TreeDir) => {
    node.dirs.sort((a, b) => a.name.localeCompare(b.name));
    node.files.sort((a, b) => a.path.localeCompare(b.path));
    node.dirs.forEach(sortTree);
  };
  sortTree(root);
  return root;
}

function descendants(dir: TreeDir): ResourceItem[] {
  return [...dir.files, ...dir.dirs.flatMap(descendants)];
}

function sharedTags(items: ResourceItem[]): string[] {
  if (items.length === 0) return [];
  return items[0].tags.filter((t) => items.every((i) => i.tags.includes(t)));
}

type Props = {
  items: ResourceItem[];
  vocabulary: string[];
  onSaveTags: (id: number, tags: string[]) => void;
  onBulkTags: (pathPrefix: string, tags: string[]) => void;
};

function Branch({ dir, actions }: { dir: TreeDir; actions: Props }) {
  return (
    <ul className="tree">
      {dir.dirs.map((child) => (
        <Directory key={child.path} dir={child} actions={actions} />
      ))}
      {dir.files.map((file) => (
        <li key={file.id}>
          <div className="row">
            <File size={15} />
            {file.path.split("/").pop()}
            <TagChips
              tags={file.tags}
              vocabulary={actions.vocabulary}
              onChange={(tags) => actions.onSaveTags(file.id, tags)}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}
function Directory({ dir, actions }: { dir: TreeDir; actions: Props }) {
  const [open, setOpen] = useState(false);
  const children = descendants(dir);
  return (
    <li>
      <div className="row">
        <button
          className="textlink"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Folder />
          {dir.name} · {children.length}
        </button>
        <TagChips
          vocabulary={actions.vocabulary}
          tags={sharedTags(children)}
          onChange={(tags) => actions.onBulkTags(dir.path, tags)}
        />
      </div>
      {open && <Branch dir={dir} actions={actions} />}
    </li>
  );
}
export function ItemTree(props: Props) {
  const tree = useMemo(() => buildTree(props.items), [props.items]);
  return <Branch dir={tree} actions={props} />;
}

import { useState } from 'react';
import {
  useAddWorkspaceMutation,
  useDeleteFileEntryMutation,
  useLazyReadFileContentQuery,
  useListFilesQuery,
  useListWorkspacesQuery,
  useRemoveWorkspaceMutation,
  useWriteFileContentMutation,
} from '../api/lumiApi';
import type { FriendlyApiError } from '../api/types';
import { Badge, Button, Input, Textarea } from '../components/atoms';
import { AlertBox, ListStateView } from '../components/molecules';

function formatBytes(bytes: number): string {
  if (bytes === 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function FilesPage() {
  const [newRoot, setNewRoot] = useState('');
  const [currentPath, setCurrentPath] = useState('.');
  const [editingPath, setEditingPath] = useState<string | null>(null);
  const [fileContent, setFileContent] = useState('');
  const [boundaryError, setBoundaryError] = useState<string | null>(null);

  const { data: wsData } = useListWorkspacesQuery();
  const [addWorkspace] = useAddWorkspaceMutation();
  const [removeWorkspace] = useRemoveWorkspaceMutation();
  const { data: files = [], isLoading, isError, error, refetch } = useListFilesQuery(currentPath);
  const [readFile] = useLazyReadFileContentQuery();
  const [writeFile] = useWriteFileContentMutation();
  const [deleteFile] = useDeleteFileEntryMutation();

  const roots = wsData?.items ?? [];
  const apiErr = error as FriendlyApiError | undefined;
  const isBlocked = isError && (apiErr?.status === 403 || apiErr?.kind === 'wrong_token');

  async function handleOpenFile(path: string) {
    setBoundaryError(null);
    const res = await readFile(path);
    if (res.data) {
      setEditingPath(res.data.path);
      setFileContent(res.data.content);
    } else {
      setBoundaryError(`Opening '${path}' was blocked because it is outside allowed folders.`);
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '290px minmax(0, 1fr)', gap: 16, alignItems: 'start' }}>
      <aside className="lumi-card" style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <h2 style={{ margin: '0 0 4px', fontSize: 15 }}>Folders Lumi may use</h2>
          <p style={{ margin: 0, fontSize: 12, color: 'var(--text-2)' }}>
            Anything outside these folders is out of reach for chat, assistants, workflows, and the knowledge base.
          </p>
        </div>

        <div style={{ display: 'flex', gap: 6 }}>
          <Input
            value={newRoot}
            onChange={(e) => setNewRoot(e.target.value)}
            placeholder="Absolute folder path…"
          />
          <Button
            size="sm"
            variant="primary"
            onClick={async () => {
              if (!newRoot.trim()) return;
              await addWorkspace(newRoot.trim());
              setNewRoot('');
            }}
          >
            Add
          </Button>
        </div>

        {roots.length === 0 ? (
          <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-3)' }}>No folders allowed yet.</p>
        ) : (
          <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
            {roots.map((root) => (
              <li
                key={root}
                style={{
                  border: '1px solid var(--border)',
                  borderRadius: 'var(--radius-sm)',
                  padding: '8px 10px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 6,
                }}
              >
                <button
                  type="button"
                  onClick={() => {
                    setCurrentPath(root);
                    setEditingPath(null);
                    setBoundaryError(null);
                  }}
                  style={{
                    border: 'none',
                    background: 'none',
                    padding: 0,
                    textAlign: 'left',
                    cursor: 'pointer',
                    fontSize: 12.5,
                    fontFamily: 'var(--font-mono)',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                  title={root}
                >
                  📁 {root}
                </button>
                <Button size="sm" onClick={() => removeWorkspace(root)}>
                  ×
                </Button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <section className="lumi-card" style={{ padding: '16px 18px', display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 13 }}>{currentPath}</span>
            <Badge tone={isBlocked ? 'err' : 'ok'}>{isBlocked ? 'Blocked' : 'Allowed'}</Badge>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <Input
              value={currentPath}
              onChange={(e) => setCurrentPath(e.target.value)}
              style={{ width: 240 }}
              aria-label="Browse folder path"
            />
            <Button size="sm" onClick={() => refetch()}>
              Open
            </Button>
          </div>
        </div>

        {(isBlocked || boundaryError) && (
          <AlertBox tone="warn">
            <strong>That folder is outside the folders you allowed.</strong>{' '}
            {boundaryError ?? apiErr?.message} Add it on the left if you want Lumi to use it.
          </AlertBox>
        )}

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError && !isBlocked ? (
          <ListStateView kind="error" actionLabel="Try again" onAction={() => refetch()} />
        ) : !isBlocked && files.length === 0 ? (
          <ListStateView kind="empty" title="Folder is empty" description="No files inside this allowed folder yet." />
        ) : !isBlocked ? (
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ textAlign: 'left', fontSize: 11, textTransform: 'uppercase', color: 'var(--text-3)' }}>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Name</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Size</th>
                <th style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {files.map((entry) => (
                <tr key={entry.path}>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    <button
                      type="button"
                      onClick={() => (entry.is_dir ? setCurrentPath(entry.path) : handleOpenFile(entry.path))}
                      style={{ border: 'none', background: 'none', padding: 0, cursor: 'pointer', fontWeight: 500 }}
                    >
                      {entry.is_dir ? '📁 ' : '📄 '}
                      {entry.name}
                    </button>
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)', fontSize: 12.5, color: 'var(--text-2)' }}>
                    {formatBytes(entry.size_bytes)}
                  </td>
                  <td style={{ padding: '8px', borderBottom: '1px solid var(--border)' }}>
                    {!entry.is_dir && (
                      <Button size="sm" onClick={() => deleteFile(entry.path)}>
                        Delete
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}

        {editingPath && (
          <div style={{ borderTop: '1px solid var(--border)', paddingTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong style={{ fontSize: 12.5, fontFamily: 'var(--font-mono)' }}>{editingPath}</strong>
              <div style={{ display: 'flex', gap: 8 }}>
                <Button size="sm" onClick={() => setEditingPath(null)}>Close</Button>
                <Button
                  size="sm"
                  variant="primary"
                  onClick={async () => {
                    await writeFile({ path: editingPath, content: fileContent });
                    setEditingPath(null);
                  }}
                >
                  Save file
                </Button>
              </div>
            </div>
            <Textarea value={fileContent} onChange={(e) => setFileContent(e.target.value)} style={{ minHeight: 200, fontFamily: 'var(--font-mono)' }} />
          </div>
        )}
      </section>
    </div>
  );
}

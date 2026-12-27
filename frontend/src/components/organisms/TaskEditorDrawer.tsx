import { useEffect, useState, type FormEvent } from 'react';
import { Button, Select, Textarea } from '../atoms';
import { FormField, SaveStatusPill, type SaveStatusKind } from '../molecules';
import type { TaskRecord, TaskStatus } from '../../api/types';
import styles from './TaskEditorDrawer.module.scss';

const MAX_DESC = 5000;

export interface TaskDraftValues {
  title: string;
  description: string;
  status: TaskStatus;
  priority: number;
  due_at: string;
}

export function TaskEditorDrawer({
  task,
  isNew,
  saveStatus,
  onSave,
  onDelete,
  onRestore,
  onCancel,
}: {
  task: TaskRecord | null;
  isNew: boolean;
  saveStatus: SaveStatusKind;
  onSave: (values: TaskDraftValues) => void;
  onDelete?: (id: string) => void;
  onRestore?: (id: string) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [status, setStatus] = useState<TaskStatus>('open');
  const [priority, setPriority] = useState(3);
  const [dueAt, setDueAt] = useState('');
  const [titleError, setTitleError] = useState('');
  const [descError, setDescError] = useState('');

  useEffect(() => {
    setTitle(task?.title ?? '');
    setDescription(task?.description ?? '');
    setStatus(task?.status ?? 'open');
    setPriority(task?.priority ?? 3);
    setDueAt(task?.due_at ? task.due_at.slice(0, 16) : '');
    setTitleError('');
    setDescError('');
  }, [task, isNew]);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    let invalid = false;
    if (!title.trim()) {
      setTitleError('Title is required.');
      invalid = true;
    } else if (title.trim().length > 250) {
      setTitleError('Title must be 250 characters or fewer.');
      invalid = true;
    } else {
      setTitleError('');
    }
    if (description.length > MAX_DESC) {
      setDescError(`Notes are limited to ${MAX_DESC} characters.`);
      invalid = true;
    } else {
      setDescError('');
    }
    if (invalid) return;

    onSave({
      title: title.trim(),
      description,
      status,
      priority,
      due_at: dueAt ? new Date(dueAt).toISOString() : '',
    });
  }

  return (
    <form className={`lumi-card ${styles.drawer}`} onSubmit={handleSubmit} noValidate>
      <div className={styles.header}>
        <h3>{isNew ? 'New task' : 'Edit task'}</h3>
        <SaveStatusPill status={saveStatus} />
      </div>

      <FormField
        id="task-title"
        label="Title *"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="What needs to be done?"
        errorText={titleError}
        disabled={Boolean(task?.deleted_at)}
      />

      <FormField
        id="task-due"
        label="Due"
        type="datetime-local"
        value={dueAt}
        onChange={(e) => setDueAt(e.target.value)}
        disabled={Boolean(task?.deleted_at)}
      />

      <div className={styles.row2}>
        <div>
          <label className={styles.label} htmlFor="task-status">Status</label>
          <Select
            id="task-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as TaskStatus)}
            disabled={Boolean(task?.deleted_at)}
            style={{ width: '100%' }}
          >
            <option value="open">Open</option>
            <option value="in_progress">In progress</option>
            <option value="completed">Done</option>
          </Select>
        </div>
        <div>
          <label className={styles.label} htmlFor="task-priority">Priority</label>
          <Select
            id="task-priority"
            value={priority}
            onChange={(e) => setPriority(Number(e.target.value))}
            disabled={Boolean(task?.deleted_at)}
            style={{ width: '100%' }}
          >
            <option value={1}>High (1)</option>
            <option value={2}>Medium (2)</option>
            <option value={3}>Normal (3)</option>
            <option value={4}>Low (4)</option>
          </Select>
        </div>
      </div>

      <div>
        <label className={styles.label} htmlFor="task-notes">Notes</label>
        <Textarea
          id="task-notes"
          value={description}
          hasError={Boolean(descError)}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Add details…"
          disabled={Boolean(task?.deleted_at)}
        />
        <div className={styles.counter}>
          {descError || `${description.length} / ${MAX_DESC} characters`}
        </div>
      </div>

      <div className={styles.footer}>
        <span>{task ? `Version ${task.version}` : 'Draft'}</span>
        <div className={styles.actions}>
          {task && !task.deleted_at && onDelete && (
            <Button size="sm" onClick={() => onDelete(task.id)}>
              Delete
            </Button>
          )}
          {task?.deleted_at && onRestore ? (
            <Button size="sm" variant="primary" onClick={() => onRestore(task.id)}>
              Restore
            </Button>
          ) : (
            <>
              <Button size="sm" onClick={onCancel}>
                Cancel
              </Button>
              <Button size="sm" type="submit" variant="primary" disabled={saveStatus === 'saving'}>
                Save
              </Button>
            </>
          )}
        </div>
      </div>
    </form>
  );
}

import { useCallback, useEffect, useMemo, useState } from 'react';
import Card from '../components/ui/Card';
import Button from '../components/ui/Button';
import Modal from '../components/ui/Modal';
import ErrorState from '../components/ui/ErrorState';
import EmptyState from '../components/ui/EmptyState';
import { useToast } from '../context/ToastContext';
import { catalogService as api, GUIDE_ACCEPT, INSTALLER_ACCEPT } from '../api/catalogService';

const INPUT = 'mt-1 block w-full rounded-lg border border-ink-200 bg-white px-3 py-2 text-sm text-ink-900 focus:outline-none focus:ring-2 focus:ring-brand-300';
const OS = { ANY: 'Windows compatible', WINDOWS: 'Windows' };
const REQUIREMENTS = ['REQUIRED', 'RECOMMENDED', 'OPTIONAL'];
const REQ_LABEL = { REQUIRED: 'Required', RECOMMENDED: 'Recommended', OPTIONAL: 'Optional' };
const REQ_CLASS = { REQUIRED: 'bg-red-50 text-red-700', RECOMMENDED: 'bg-blue-50 text-blue-700', OPTIONAL: 'bg-ink-100 text-ink-700' };
const CATEGORIES = ['IDE / Editor', 'Runtime', 'Database', 'Testing', 'Cloud / DevOps', 'Communication', 'Security', 'Other'];

function Field({ label, children, hint, required = false }) {
  return <label className="block text-sm font-medium text-ink-700">{label}{required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}{children}{hint && <span className="block mt-1 text-xs font-normal text-ink-400">{hint}</span>}</label>;
}
function UploadProgress({ progress }) {
  if (!progress) return null;
  return <div role="status" aria-live="polite" className="rounded-lg border border-brand-100 bg-brand-50 p-3 text-xs text-brand-800">
    <p className="font-medium">{progress.fileName ? `${progress.fileName} · ` : ''}{progress.phase}{progress.percent != null ? ` · ${progress.percent}%` : ''}</p>
    {progress.percent != null
      ? <progress className="mt-2 block h-2 w-full accent-brand-600" max="100" value={progress.percent} />
      : <progress className="mt-2 block h-2 w-full accent-brand-600" max="100" />}
  </div>;
}
function DownloadProgress({ progress }) {
  if (!progress) return null;
  return <div role="status" aria-live="polite" className="min-w-48 rounded-lg border border-brand-100 bg-brand-50 p-2 text-xs text-brand-800">
    <p className="font-medium">{progress.phase}{progress.percent != null ? ` · ${progress.percent}%` : ''}</p>
    {progress.percent != null
      ? <progress className="mt-2 block h-2 w-full accent-brand-600" max="100" value={progress.percent} />
      : <progress className="mt-2 block h-2 w-full accent-brand-600" max="100" />}
  </div>;
}
function Chip({ children, className = '' }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-[11px] font-semibold ${className || 'bg-ink-100 text-ink-600'}`}>{children}</span>;
}
function GuideIcon() { return <span aria-hidden="true">▤</span>; }
function hasGuide(g) { return !!(g?.text || g?.url || g?.hasFile); }
function guideValues(g = {}) {
  const present = [!!g.text, !!g.url, !!g.hasFile].filter(Boolean).length;
  const guideType = present > 1 ? 'COMBINED' : g.text ? 'TEXT' : g.url ? 'LINK' : g.hasFile ? 'DOCUMENT' : 'NONE';
  return { guideType, guideText: g.text || '', guideUrl: g.url || '', removeGuideFile: false };
}
function guidePayload(form, existing) {
  const type = form.guideType || 'NONE';
  const withText = type === 'TEXT' || type === 'COMBINED';
  const withLink = type === 'LINK' || type === 'COMBINED';
  const withFile = type === 'DOCUMENT' || type === 'COMBINED';
  return {
    guideText: withText ? form.guideText : '',
    guideUrl: withLink ? form.guideUrl : '',
    removeGuideFile: form.removeGuideFile || (!!existing?.hasFile && !withFile)
  };
}
function GuideFields({ form, setForm, file, setFile, existing, uploadsEnabled, version }) {
  const set = (k, v) => setForm(prev => ({ ...prev, [k]: v }));
  const guideType = form.guideType || 'NONE';
  const supportsText = guideType === 'TEXT' || guideType === 'COMBINED';
  const supportsLink = guideType === 'LINK' || guideType === 'COMBINED';
  const supportsFile = guideType === 'DOCUMENT' || guideType === 'COMBINED';
  const hasCombinedExisting = [!!existing?.text, !!existing?.url, !!existing?.hasFile].filter(Boolean).length > 1;
  return (
    <fieldset className="space-y-3 border border-ink-200 rounded-xl p-4 bg-ink-50/40">
      <legend className="px-2 text-sm font-semibold text-ink-800">Installation guide <span className="font-normal text-ink-400">(optional)</span></legend>
      <p className="text-xs text-ink-500">{version ? 'Choose how users should access this version’s guide. Leave it empty to use the general software guide.' : 'Choose one guide format for this software.'}</p>
      <Field label="Guide format">
        <select className={INPUT} value={guideType} onChange={e => set('guideType', e.target.value)}>
          <option value="NONE">No guide</option>
          <option value="TEXT">Write instructions</option>
          <option value="LINK">Documentation link</option>
          <option value="DOCUMENT">Upload a document</option>
          {hasCombinedExisting && <option value="COMBINED">Keep existing combined guide</option>}
        </select>
      </Field>
      {supportsText && <Field label="Written instructions">
        <textarea rows={5} maxLength={15000} className={INPUT} value={form.guideText} onChange={e => set('guideText', e.target.value)} placeholder={'1. Download the installer.\n2. Run the setup.\n3. Configure environment variables and verify the version.'} />
      </Field>}
      {supportsLink && <Field label="Documentation link">
        <input type="url" maxLength={2048} className={INPUT} value={form.guideUrl} onChange={e => set('guideUrl', e.target.value)} placeholder="https://docs.example.com/install" />
      </Field>}
      {supportsFile && <Field label="Installation document" hint="Files are stored privately in S3. Upload PDF, Word, text, Markdown or another supported file (up to 3 MiB).">
        <input type="file" accept={GUIDE_ACCEPT} required={guideType === 'DOCUMENT' && uploadsEnabled && !existing?.hasFile && !file}
          disabled={!uploadsEnabled} className={INPUT} onChange={e => { setFile(e.target.files?.[0] || null); set('removeGuideFile', false); }} />
      </Field>}
      {supportsFile && !uploadsEnabled && <p className="text-xs text-amber-700">Document uploads are unavailable until an admin configures private catalog storage. Text and links still work.</p>}
      {file && <p className="text-xs text-brand-600 break-all">New attachment: {file.name}</p>}
      {supportsFile && existing?.hasFile && !file && (
        <label className="flex items-center gap-2 text-xs text-ink-600">
          <input type="checkbox" checked={form.removeGuideFile} onChange={e => set('removeGuideFile', e.target.checked)} />
          Remove existing document ({existing.fileName})
        </label>
      )}
    </fieldset>
  );
}

function ToolForm({ tool, data, onClose, onSaved, onAddVersion }) {
  const toast = useToast();
  const [form, setForm] = useState({ name: tool?.name || '', category: tool?.category || '', description: tool?.description || '',
    ownerTeam: tool?.ownerTeam || data.editorTeams[0] || '', ...guideValues(tool?.guide || {}) });
  const existingTool = !tool && form.name.trim()
    ? data.tools.find(item => item.name.toLowerCase() === form.name.trim().toLowerCase())
    : null;
  const [targetTeams, setTargetTeams] = useState([tool?.ownerTeam || data.editorTeams[0] || '']);
  const [initialVersion, setInitialVersion] = useState({ version: '', sourceType: 'LINK', url: '', recommended: true });
  const [installer, setInstaller] = useState(null);
  const [file, setFile] = useState(null);
  const [saving, setSaving] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(null);
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
  const setInitial = (k, v) => setInitialVersion(f => ({ ...f, [k]: v }));
  function changeOwnerTeam(team) {
    set('ownerTeam', team);
    setTargetTeams(current => [...new Set([...current.filter(t => t !== form.ownerTeam), team])]);
  }
  async function submit(e) {
    e.preventDefault();
    if (existingTool) return;
    setSaving(true);
    try {
      if (!tool) {
        if (!initialVersion.version.trim()) throw new Error('Enter the initial Windows version.');
        if (initialVersion.sourceType === 'LINK' && !initialVersion.url.trim()) throw new Error('Enter the download link.');
        if (initialVersion.sourceType === 'S3' && !data.uploadsEnabled) throw new Error('Private file uploads are not configured. Ask an admin to configure catalog storage.');
        if (initialVersion.sourceType === 'S3' && !installer) throw new Error('Choose the installer package to upload.');
      }
      if (form.guideType === 'DOCUMENT' && !data.uploadsEnabled && !tool?.guide?.hasFile) throw new Error('Document uploads are not configured. Ask an admin to configure catalog storage.');
      const guideUploadTicket = file && ['DOCUMENT', 'COMBINED'].includes(form.guideType)
        ? await api.upload(file, form.ownerTeam, 'GUIDE', setUploadProgress) : undefined;
      const uploadTicket = !tool && initialVersion.sourceType === 'S3'
        ? await api.upload(installer, form.ownerTeam, 'INSTALLER', setUploadProgress) : undefined;
      if (guideUploadTicket || uploadTicket) {
        setUploadProgress({ phase: 'Verifying and publishing file in S3' });
      }
      const fields = { ...form };
      delete fields.guideType;
      const payload = { ...fields, ...guidePayload(form, tool?.guide), id: tool?.id, guideUploadTicket,
        ...(!tool ? { assignments: targetTeams.map(team => ({ team, requirement: 'REQUIRED' })) } : {}) };
      if (!tool) {
        payload.initialVersion = {
          version: initialVersion.version, os: 'WINDOWS', sourceType: initialVersion.sourceType,
          url: initialVersion.sourceType === 'LINK' ? initialVersion.url : '',
          recommended: initialVersion.recommended, deprecated: false, uploadTicket
        };
      }
      await api.saveTool(payload);
      toast.success(tool ? 'Software updated.' : 'Software and Windows download added.');
      onSaved();
    } catch (e) { toast.error(e.message); } finally { setSaving(false); }
  }
  return <Modal open title={tool ? 'Edit software' : 'Add software'} onClose={() => !saving && onClose()} width="max-w-4xl"
    footer={<><Button variant="secondary" disabled={saving} onClick={onClose}>Cancel</Button><Button type="submit" form="catalog-tool-form" loading={saving} disabled={!!existingTool}>Save software</Button></>}>
    <form id="catalog-tool-form" onSubmit={submit} className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr]">
        <Field label="Software / app name" hint="Use one entry per app (for example Java or Python); add each release under that app."><input required maxLength={60} className={INPUT} value={form.name} onChange={e => set('name', e.target.value)} placeholder="e.g. Java Development Kit" /></Field>
        <Field label="Category" hint="Groups similar apps together, for example IDE / Editor, Runtime or Database."><input list="catalog-categories" maxLength={30} className={INPUT} value={form.category} onChange={e => set('category', e.target.value)} placeholder="Runtime" /><datalist id="catalog-categories">{CATEGORIES.map(c => <option key={c} value={c} />)}</datalist></Field>
        <Field label="Owning team"><select required disabled={!!tool} className={INPUT} value={form.ownerTeam} onChange={e => changeOwnerTeam(e.target.value)}>{data.editorTeams.map(t => <option key={t}>{t}</option>)}</select></Field>
      </div>
      {existingTool && <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        <p><b>{existingTool.name}</b> is already in the catalog. Add another version under that entry instead of creating a duplicate.</p>
        {existingTool.canEdit
          ? <Button type="button" size="sm" className="mt-2" onClick={() => onAddVersion(existingTool)}>Add a version to {existingTool.name}</Button>
          : <p className="mt-2 text-xs">Ask the owning team’s catalog editor to add the new version.</p>}
      </div>}
      {!tool && <fieldset className="space-y-2 border border-ink-200 rounded-xl p-4">
        <legend className="px-2 text-sm font-semibold text-ink-800">Available to teams</legend>
        <p className="text-xs text-ink-500">Choose Developer, QA and/or DevOps. People can also find other teams’ apps in All software.</p>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {data.teams.map(team => <label key={team} className="flex items-center gap-2 text-sm text-ink-700">
            <input type="checkbox" checked={targetTeams.includes(team)} disabled={team === form.ownerTeam || !data.isAdmin}
              onChange={e => setTargetTeams(current => e.target.checked
                ? [...new Set([...current, team])]
                : current.filter(t => t !== team))} />
            {team}{team === form.ownerTeam ? ' (owning team)' : ''}
          </label>)}
        </div>
      </fieldset>}
      {!tool && <fieldset className="space-y-3 border border-ink-200 rounded-xl p-4 bg-ink-50/40">
        <legend className="px-2 text-sm font-semibold text-ink-800">Windows app download</legend>
        <div className="grid sm:grid-cols-2 gap-3">
          <Field label="Version" required><input required maxLength={30} className={INPUT} value={initialVersion.version} onChange={e => setInitial('version', e.target.value)} placeholder="e.g. 21.0.5" /></Field>
          <Field label="Download source"><select className={INPUT} value={initialVersion.sourceType} onChange={e => setInitial('sourceType', e.target.value)}>
              <option value="LINK">App / Drive link</option>
              <option value="S3">Upload ZIP or installer file</option>
          </select></Field>
        </div>
        {!data.uploadsEnabled && <p className="text-xs text-amber-700">File uploads are unavailable until an admin configures private catalog storage. App and Drive links are available.</p>}
        {initialVersion.sourceType === 'LINK' ? <>
          <Field label="App, Drive or vendor link" required><input required type="url" maxLength={2048} className={INPUT} value={initialVersion.url} onChange={e => setInitial('url', e.target.value)} placeholder="https://..." /></Field>
        </> : <Field label="Upload app file" required hint="Stored privately in S3 · ZIP, JAR, MSI or EXE · up to 1 GiB">
            <input type="file" accept={INSTALLER_ACCEPT} required disabled={!data.uploadsEnabled} className={INPUT} onChange={e => setInstaller(e.target.files?.[0] || null)} />
            {installer && <span className="block mt-1 text-xs text-brand-600 break-all">{installer.name}</span>}
        </Field>}
        <label className="flex items-center gap-2 text-sm text-ink-700">
          <input type="checkbox" checked={initialVersion.recommended} onChange={e => setInitial('recommended', e.target.checked)} />
          Recommend this version
        </label>
      </fieldset>}
      <div className="space-y-4">
        <Field label="Description"><textarea rows={3} maxLength={5000} className={INPUT} value={form.description} onChange={e => set('description', e.target.value)} /></Field>
        <GuideFields form={form} setForm={setForm} file={file} setFile={setFile} existing={tool?.guide} uploadsEnabled={data.uploadsEnabled} />
      </div>
      <UploadProgress progress={uploadProgress} />
    </form>
  </Modal>;
}

function VersionForm({ tool, version, data, onClose, onSaved }) {
  const toast = useToast();
  const [form, setForm] = useState({ version: version?.version || '', sourceType: version?.sourceType || 'LINK',
    url: version?.url || '',
    notes: version?.notes || '', recommended: !!version?.recommended, deprecated: !!version?.deprecated, ...guideValues(version?.guide || {}) });
  const [installer, setInstaller] = useState(null);
  const [file, setFile] = useState(null);
  const [saving, setSaving] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(null);
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
  async function submit(e) {
    e.preventDefault(); setSaving(true);
    try {
      if (form.sourceType === 'S3' && !data.uploadsEnabled && !version?.fileName) throw new Error('File uploads are not configured. Ask an admin to configure catalog storage.');
      if (form.sourceType === 'S3' && !installer && !version?.fileName) throw new Error('Choose the installer package to upload.');
      if (form.guideType === 'DOCUMENT' && !data.uploadsEnabled && !version?.guide?.hasFile) throw new Error('Document uploads are not configured. Ask an admin to configure catalog storage.');
      const uploadTicket = form.sourceType === 'S3' && installer
        ? await api.upload(installer, tool.ownerTeam, 'INSTALLER', setUploadProgress) : undefined;
      const guideUploadTicket = file && ['DOCUMENT', 'COMBINED'].includes(form.guideType)
        ? await api.upload(file, tool.ownerTeam, 'GUIDE', setUploadProgress) : undefined;
      if (uploadTicket || guideUploadTicket) {
        setUploadProgress({ phase: 'Verifying and publishing file in S3' });
      }
      const fields = { ...form };
      delete fields.guideType;
      await api.saveVersion({ ...fields, ...guidePayload(form, version?.guide), id: version?.id,
        toolId: tool.id, os: 'WINDOWS', uploadTicket, guideUploadTicket });
      toast.success('Software version saved.'); onSaved();
    } catch (e) { toast.error(e.message); } finally { setSaving(false); }
  }
  return <Modal open title={version ? `Edit version · ${tool.name}` : `Add version · ${tool.name}`} onClose={() => !saving && onClose()} width="max-w-4xl"
    footer={<><Button variant="secondary" disabled={saving} onClick={onClose}>Cancel</Button><Button type="submit" form="catalog-version-form" loading={saving}>Save version</Button></>}>
    <form id="catalog-version-form" className="space-y-4" onSubmit={submit}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Version" required hint="Use the release number for this software. Each version can have its own link or uploaded package and installation guide."><input className={INPUT} required maxLength={30} placeholder="e.g. 21.0.5 or 3.12.2" value={form.version} onChange={e => set('version', e.target.value)} /></Field>
        <Field label="Download source"><select className={INPUT} value={form.sourceType} onChange={e => set('sourceType', e.target.value)}><option value="LINK">App / Drive link</option><option value="S3">Upload ZIP or installer file</option></select></Field>
      </div>
      {form.sourceType === 'LINK' ? <>
        <Field label="App, Drive or vendor link" required><input required type="url" maxLength={2048} className={INPUT} value={form.url} onChange={e => set('url', e.target.value)} placeholder="https://..." /></Field>
      </> : <Field label="Upload app file" required={version?.sourceType !== 'S3' || !version?.fileName} hint="Stored privately in S3 · ZIP, JAR, MSI or EXE · up to 1 GiB">
        <input type="file" accept={INSTALLER_ACCEPT} required={version?.sourceType !== 'S3' || !version?.fileName} disabled={!data.uploadsEnabled} className={INPUT} onChange={e => setInstaller(e.target.files?.[0] || null)} />
        {version?.fileName && <span className="block text-xs mt-1">Current: {version.fileName}</span>}
      </Field>}
      {form.sourceType === 'S3' && !data.uploadsEnabled && <p className="text-xs text-amber-700">File uploads are unavailable until an admin configures private catalog storage.</p>}
      <div className="flex flex-wrap gap-4 text-sm text-ink-700">
        <label className="flex gap-2 items-center"><input type="checkbox" checked={form.recommended} disabled={form.deprecated} onChange={e => set('recommended', e.target.checked)} /> Company recommended</label>
        <label className="flex gap-2 items-center"><input type="checkbox" checked={form.deprecated} onChange={e => setForm(f => ({ ...f, deprecated: e.target.checked, recommended: e.target.checked ? false : f.recommended }))} /> Deprecated / legacy</label>
      </div>
      <div className="space-y-4">
        <Field label="Version notes"><textarea rows={3} className={INPUT} maxLength={5000} value={form.notes} onChange={e => set('notes', e.target.value)} placeholder="Compatibility, supported projects, release notes..." /></Field>
        <GuideFields form={form} setForm={setForm} file={file} setFile={setFile} existing={version?.guide} uploadsEnabled={data.uploadsEnabled} version />
      </div>
      <UploadProgress progress={uploadProgress} />
    </form>
  </Modal>;
}

function Assignments({ tool, data, onClose, onSaved }) {
  const toast = useToast();
  const [rows, setRows] = useState(tool.assignments);
  const [form, setForm] = useState({ team: tool.ownerTeam, level: '', requirement: 'REQUIRED' });
  const [busy, setBusy] = useState(false);
  const allowed = data.isAdmin ? data.teams : [tool.ownerTeam];
  async function save(e, row = form, remove = false) {
    e?.preventDefault(); setBusy(true);
    try {
      await api.assignment({ ...row, toolId: tool.id, remove });
      const next = (await api.list()).tools.find(t => t.id === tool.id);
      setRows(next?.assignments || []); toast.success(remove ? 'Assignment removed.' : 'Assignment saved.'); onSaved(false);
    } catch (e) { toast.error(e.message); } finally { setBusy(false); }
  }
  return <Modal open title={`Assignments · ${tool.name}`} onClose={() => !busy && onClose()} width="max-w-2xl" footer={<Button variant="secondary" disabled={busy} onClick={onClose}>Done</Button>}>
    <p className="text-sm text-ink-500 mb-4">A specific designation overrides the All levels assignment. Only admins can assign a tool across teams.</p>
    <div className="divide-y divide-ink-100 mb-5">
      {rows.map(a => <div className="py-2 flex items-center gap-2" key={a.id}><div className="flex-1 text-sm"><b>{a.team}</b> · {a.level || 'All levels'} · {REQ_LABEL[a.requirement]}</div>{allowed.includes(a.team) && <Button size="sm" variant="ghost" disabled={busy} onClick={e => save(e, a, true)}>Remove</Button>}</div>)}
      {!rows.length && <p className="text-sm text-ink-400">No assignments.</p>}
    </div>
    <form className="space-y-3" onSubmit={save}>
      <div className="grid sm:grid-cols-3 gap-2">
        <Field label="Team"><select className={INPUT} value={form.team} onChange={e => setForm(f=>({...f,team:e.target.value}))}>{allowed.map(t => <option key={t}>{t}</option>)}</select></Field>
        <Field label="Designation"><select className={INPUT} value={form.level} onChange={e => setForm(f=>({...f,level:e.target.value}))}><option value="">All levels</option>{data.levels.map(l => <option key={l}>{l}</option>)}</select></Field>
        <Field label="Requirement"><select className={INPUT} value={form.requirement} onChange={e => setForm(f=>({...f,requirement:e.target.value}))}>{REQUIREMENTS.map(r => <option value={r} key={r}>{REQ_LABEL[r]}</option>)}</select></Field>
      </div>
      <Button type="submit" loading={busy}>Add / update assignment</Button>
    </form>
  </Modal>;
}

const MAX_BLOB_DOWNLOAD_BYTES = 100 * 1024 * 1024;

async function saveResponseToFile(response, handle, onProgress) {
  const reader = response.body?.getReader();
  if (!reader) throw new Error('This browser cannot stream the download to disk.');
  const writer = await handle.createWritable();
  const total = Number(response.headers.get('Content-Length'));
  let loaded = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      await writer.write(value);
      loaded += value.byteLength;
      onProgress({
        phase: 'Downloading',
        percent: Number.isFinite(total) && total > 0 ? Math.min(99, Math.floor(loaded / total * 100)) : null,
        active: true,
      });
    }
    if (Number.isFinite(total) && total > 0 && loaded !== total) {
      throw new Error('The download ended before the complete file was received.');
    }
    await writer.close();
  } catch (error) {
    await reader.cancel().catch(() => {});
    await writer.abort().catch(() => {});
    throw error;
  }
}

async function saveResponseAsBlob(response, fileName, onProgress) {
  const reader = response.body?.getReader();
  if (!reader) throw new Error('This browser cannot report download progress.');
  const total = Number(response.headers.get('Content-Length'));
  const chunks = [];
  let loaded = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    loaded += value.byteLength;
    onProgress({
      phase: 'Downloading',
      percent: Number.isFinite(total) && total > 0 ? Math.min(99, Math.floor(loaded / total * 100)) : null,
      active: true,
    });
  }
  if (Number.isFinite(total) && total > 0 && loaded !== total) {
    throw new Error('The download ended before the complete file was received.');
  }
  const blob = new Blob(chunks, { type: response.headers.get('Content-Type') || 'application/octet-stream' });
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = fileName;
  anchor.hidden = true;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
}

async function openDownload(tool, version, kind, toast, onProgress, progressKey) {
  const isFileDownload = kind === 'GUIDE_FILE' ||
    (kind === 'INSTALLER' && version?.sourceType === 'S3');
  const tab = isFileDownload ? null : window.open('about:blank', '_blank');
  if (!isFileDownload && !tab) { toast.error('Allow pop-ups for OPSFlow to open this link.'); return false; }
  if (tab) tab.opener = null;
  const report = progress => onProgress?.(progress ? { ...progress, key: progressKey } : null);
  try {
    let fileName;
    let fileHandle;
    if (isFileDownload) {
      const guide = hasGuide(version?.guide) ? version.guide : tool.guide;
      const requestedName = kind === 'GUIDE_FILE'
        ? guide?.fileName
        : version?.fileName || `${tool.name}-${version?.version || 'download'}.zip`;
      fileName = String(requestedName || 'software-download')
        .replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_');
      report({ phase: 'Preparing secure download', active: true });
      if (typeof window.showSaveFilePicker === 'function') {
        try {
          fileHandle = await window.showSaveFilePicker({ suggestedName: fileName });
        } catch (error) {
          if (error.name === 'AbortError') { report(null); return false; }
        }
      }
    }
    const { url } = await api.download({ toolId: tool.id, versionId: version?.id, kind });
    if (!isFileDownload) {
      tab.location.replace(url);
      return false;
    }
    const response = await fetch(url, { credentials: 'omit' });
    if (!response.ok) throw new Error(`The S3 download failed (HTTP ${response.status}).`);
    let completed = false;
    if (fileHandle) {
      await saveResponseToFile(response, fileHandle, report);
      report({ phase: 'Download complete', percent: 100, active: false });
      completed = true;
    } else {
      const total = Number(response.headers.get('Content-Length'));
      if (Number.isFinite(total) && total > 0 && total <= MAX_BLOB_DOWNLOAD_BYTES) {
        await saveResponseAsBlob(response, fileName, report);
        report({ phase: 'Download complete', percent: 100, active: false });
        completed = true;
      } else {
        await response.body?.cancel();
        report({ phase: 'Large download started; follow progress in your browser', active: false });
        window.location.assign(url);
      }
    }
    if (!(kind === 'INSTALLER' && version?.sourceType === 'S3' && completed)) {
      window.setTimeout(() => report(null), 3000);
    }
    return completed;
  } catch (e) {
    report(null);
    tab?.close();
    if (e.name !== 'AbortError') toast.error(e.message || 'Could not download this file.');
    return false;
  }
}

async function downloadAndMarkInstalled(tool, version, toast, onProgress, progressKey, reload) {
  const completed = await openDownload(tool, version, 'INSTALLER', toast, onProgress, progressKey);
  if (!completed || version?.sourceType !== 'S3') return;
  const report = progress => onProgress?.(progress ? { ...progress, key: progressKey } : null);
  report({ phase: 'Marking installed', percent: 100, active: true });
  try {
    await api.status({ toolId: tool.id, versionId: version.id, installed: true });
    await reload?.();
    report({ phase: 'Downloaded and marked installed', percent: 100, active: false });
    toast.success('Download complete. This version is marked installed.');
    window.setTimeout(() => report(null), 3000);
  } catch (error) {
    report({ phase: 'Download complete', percent: 100, active: false });
    toast.error(`Download completed, but installed status could not be saved: ${error.message}`);
    window.setTimeout(() => report(null), 3000);
  }
}

function GuideModal({ tool, version, onClose }) {
  const toast = useToast();
  const [downloadProgress, setDownloadProgress] = useState(null);
  const own = hasGuide(version?.guide);
  const g = own ? version.guide : tool.guide;
  return <Modal open title={`Installation guide · ${tool.name}`} onClose={onClose} width="max-w-2xl" footer={<Button variant="secondary" onClick={onClose}>Close</Button>}>
    <p className="text-xs text-ink-400 mb-4">{own ? `Version ${version.version} · ${OS[version.os]}` : 'General software guide'}</p>
    <div className="space-y-4">
      {g.text && <p className="text-sm text-ink-800 whitespace-pre-wrap break-words leading-relaxed">{g.text}</p>}
      {g.url && <div className="border border-ink-200 rounded-lg p-3"><p className="text-xs text-ink-500 break-all mb-2">{g.url}</p><Button variant="secondary" onClick={() => openDownload(tool, version, 'GUIDE_LINK', toast)}>Open documentation link ↗</Button></div>}
      {g.hasFile && <div className="border border-ink-200 rounded-lg p-3 space-y-2"><p className="font-medium text-sm break-all">{g.fileName}</p><Button disabled={downloadProgress?.active} loading={downloadProgress?.active} onClick={() => openDownload(tool, version, 'GUIDE_FILE', toast, setDownloadProgress, version?.id || tool.id)}>Download document</Button>
        {downloadProgress?.key === (version?.id || tool.id) && <DownloadProgress progress={downloadProgress} />}
      </div>}
    </div>
  </Modal>;
}
function ToolDetails({ tool, onClose, onGuide, reload }) {
  const toast = useToast();
  const [downloadProgress, setDownloadProgress] = useState(null);
  return <Modal open title={`Software details · ${tool.name}`} onClose={onClose} width="max-w-3xl"
    footer={<Button variant="secondary" onClick={onClose}>Close</Button>}>
    <div className="space-y-5">
      <div>
        <p className="text-sm text-ink-500">{tool.category || 'Software'} · {tool.ownerTeam}</p>
        {tool.createdBy && <p className="mt-1 text-xs text-ink-500">Added by {tool.createdByName || <a className="text-brand-600 hover:underline" href={`mailto:${tool.createdBy}`}>{tool.createdBy}</a>}{tool.createdByName && <> · <a className="text-brand-600 hover:underline" href={`mailto:${tool.createdBy}`}>{tool.createdBy}</a></>}</p>}
        <p className="mt-3 text-sm text-ink-700 whitespace-pre-wrap break-words">{tool.description || 'No description provided.'}</p>
      </div>
      <section className="space-y-3">
        <h4 className="font-semibold text-ink-900">Available versions</h4>
        {tool.versions.length
          ? tool.versions.map(version => <div key={version.id} className="flex flex-col gap-3 rounded-lg border border-ink-200 p-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0">
              <p className="font-medium text-sm text-ink-900">{version.version} · {OS[version.os] || 'Windows'}</p>
              {version.createdBy && <p className="mt-1 text-xs text-ink-500">Added by {version.createdByName || <a className="text-brand-600 hover:underline" href={`mailto:${version.createdBy}`}>{version.createdBy}</a>}{version.createdByName && <> · <a className="text-brand-600 hover:underline" href={`mailto:${version.createdBy}`}>{version.createdBy}</a></>}</p>}
              {(version.recommended || version.deprecated) && <p className="mt-1 text-xs text-ink-500">
                {version.recommended ? 'Company recommended' : ''}
                {version.deprecated ? `${version.recommended ? ' · ' : ''}Legacy version` : ''}
              </p>}
              {version.sourceType === 'LINK' && version.url
                ? <a href={version.url} target="_blank" rel="noopener noreferrer" className="mt-2 block break-all text-xs text-brand-600 hover:underline">{version.url}</a>
                : version.sourceType === 'S3' && version.fileName
                  ? <p className="mt-2 break-all text-xs text-ink-600">Package file: {version.fileName}</p>
                  : null}
              {version.notes && <p className="mt-2 text-sm text-ink-600 whitespace-pre-wrap break-words">{version.notes}</p>}
            </div>
            <div className="flex min-w-48 shrink-0 flex-col gap-2">
              <div className="flex flex-wrap gap-2">
                {(hasGuide(version.guide) || hasGuide(tool.guide)) && <Button size="sm" variant="secondary" onClick={() => onGuide(tool, version)}>Installation guide</Button>}
                <Button size="sm" disabled={downloadProgress?.key === version.id && downloadProgress.active}
                  loading={downloadProgress?.key === version.id && downloadProgress.active}
                  onClick={() => downloadAndMarkInstalled(tool, version, toast, setDownloadProgress, version.id, reload)}>
                  {version.sourceType === 'LINK' ? 'Open link' : 'Download package'}
                </Button>
              </div>
              {downloadProgress?.key === version.id && <DownloadProgress progress={downloadProgress} />}
            </div>
          </div>)
          : <p className="text-sm text-ink-500">No versions have been added yet.</p>}
      </section>
    </div>
  </Modal>;
}
function ToolCard({ tool, manage, onEdit, onVersion, onAssign, onArchive, onGuide, onDetails, reload }) {
  const toast = useToast();
  const available = useMemo(() => tool.versions.filter(v => v.os === 'WINDOWS' || v.os === 'ANY'), [tool]);
  const [selected, setSelected] = useState('');
  const [showOlderVersions, setShowOlderVersions] = useState(false);
  const [descriptionExpanded, setDescriptionExpanded] = useState(false);
  const [downloadProgress, setDownloadProgress] = useState(null);
  const v = available.find(x => x.id === selected) || available[0];
  const downloadKey = v?.id || tool.id;
  const isDownloading = downloadProgress?.key === downloadKey && downloadProgress.active;
  const isLatestVersion = v?.id === available[0]?.id;
  const [busy, setBusy] = useState(false);
  const longDescription = (tool.description || '').length > 180;
  const installed = !!v && v.id === tool.installedVersionId;
  async function setInstalled() {
    setBusy(true);
    try { await api.status({ toolId: tool.id, versionId: v.id, installed: !installed }); await reload(); }
    catch (e) { toast.error(e.message); } finally { setBusy(false); }
  }
  return <Card className="p-5 flex flex-col gap-4">
    <div className="flex items-start gap-3">
      <div className="h-12 w-12 shrink-0 rounded-xl bg-brand-50 border border-brand-100 flex items-center justify-center font-bold text-lg text-brand-600">{tool.name.slice(0,2).toUpperCase()}</div>
      <div className="flex-1 min-w-0"><h2 className="text-base font-bold text-ink-900 break-words"><button type="button" className="text-left hover:text-brand-600 hover:underline focus-visible:rounded" aria-label={`View ${tool.name} details`} onClick={() => onDetails(tool)}>{tool.name}</button></h2>      <p className="text-xs text-ink-400">{tool.category || 'Software'} · {tool.ownerTeam}</p>
        {tool.createdBy && <p className="mt-1 text-xs text-ink-500">Added by {tool.createdByName || <a className="text-brand-600 hover:underline" href={`mailto:${tool.createdBy}`}>{tool.createdBy}</a>}{tool.createdByName && <> · <a className="text-brand-600 hover:underline" href={`mailto:${tool.createdBy}`}>{tool.createdBy}</a></>}</p>}
        <Button size="sm" className="mt-2" onClick={() => onDetails(tool)}>Open details</Button></div>
      {tool.requirement && <Chip className={REQ_CLASS[tool.requirement]}>{REQ_LABEL[tool.requirement]}</Chip>}
    </div>
    {tool.description && <div>
      <p className={`text-sm leading-relaxed text-ink-600 break-words ${longDescription && !descriptionExpanded ? 'line-clamp-3' : ''}`}>{tool.description}</p>
      {longDescription && <button type="button" className="mt-1 text-xs font-medium text-brand-600 hover:text-brand-700" onClick={() => setDescriptionExpanded(value => !value)}>{descriptionExpanded ? 'Show less' : 'Show more'}</button>}
    </div>}
    <div className="space-y-2">
      {!!available.length ? <div>
        <div className="flex items-center justify-between gap-2 text-sm font-medium text-ink-700">
          <span>{isLatestVersion ? 'Latest version' : 'Selected version'}</span>
          {available.length > 1 && <button type="button" className="text-xs font-semibold text-brand-600 hover:text-brand-700"
            aria-expanded={showOlderVersions} onClick={() => setShowOlderVersions(value => !value)}>
            {showOlderVersions ? 'Hide versions' : `Older versions (${available.length - 1})`}
          </button>}
        </div>
        <p className="mt-1 text-sm text-ink-900">{v?.version} · {OS[v?.os] || 'Windows'}{v?.recommended ? ' · Company recommended' : ''}</p>
        {showOlderVersions && <label className="mt-2 block text-xs font-medium text-ink-500">
          Choose a version
          <select className={INPUT} value={v?.id || ''} onChange={e => setSelected(e.target.value)}>
            {available.map(x => <option key={x.id} value={x.id}>{x.version} · {OS[x.os] || 'Windows'}{x.recommended ? ' (recommended)' : ''}{x.deprecated ? ' (legacy)' : ''}</option>)}
          </select>
        </label>}
      </div> : <p className="text-xs text-ink-400">No versions available for this operating system.</p>}
      {v?.deprecated && <p className="text-xs text-amber-700">Legacy version. Install only when your project requires it.</p>}
      {v?.notes && <p className="text-xs text-ink-500 whitespace-pre-wrap break-words">{v.notes}</p>}
      {(hasGuide(v?.guide) || hasGuide(tool.guide)) && <Button size="sm" variant="ghost" onClick={() => onGuide(tool, v)}><GuideIcon /> Installation guide</Button>}
      {tool.installedVersionId && <p className="text-xs text-emerald-700">✓ Installed: {tool.versions.find(x => x.id === tool.installedVersionId)?.version || 'Previous version'} (self-reported)</p>}
    </div>
    <div className="mt-auto flex gap-2 flex-wrap">
      <Button disabled={!v || isDownloading} loading={isDownloading}
        onClick={() => downloadAndMarkInstalled(tool, v, toast, setDownloadProgress, downloadKey, reload)}>
        {v?.sourceType === 'LINK' ? 'Open link' : `Download ${v?.version || ''}`}
      </Button>
      <Button variant={installed ? 'subtle' : 'secondary'}
        className={installed ? '!border-emerald-200 !bg-emerald-50 !text-emerald-700 hover:!bg-emerald-100' : ''}
        disabled={!v} loading={busy} onClick={setInstalled}>{installed ? 'Mark not installed' : 'Mark installed'}</Button>
    </div>
    {downloadProgress?.key === downloadKey && <DownloadProgress progress={downloadProgress} />}
    {manage && tool.canEdit && <div className="pt-3 border-t border-ink-100 flex flex-wrap gap-1.5">
      <Button size="sm" variant="secondary" onClick={() => onEdit(tool)}>Edit software</Button>
      <Button size="sm" variant="secondary" onClick={() => onVersion(tool, null)}>+ Version</Button>
      <Button size="sm" variant="secondary" disabled={!v} onClick={() => onVersion(tool, v)}>Edit version</Button>
      <Button size="sm" variant="secondary" onClick={() => onAssign(tool)}>Assignments</Button>
      <Button size="sm" variant="ghost" onClick={() => onArchive(tool)}>Archive</Button>
    </div>}
  </Card>;
}

function People({ teams }) {
  const toast = useToast();
  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [loading, setLoading] = useState(true);
  async function load() { setLoading(true); setError(''); try { setRows(await api.people()); } catch(e) { setError(e.message); } finally { setLoading(false); } }
  useEffect(() => { load(); }, []);
  const searchTerm = query.trim().toLowerCase();
  const matches = searchTerm.length >= 2 ? rows.filter(p => [p.name,p.email,p.role].join(' ').toLowerCase().includes(searchTerm)) : [];
  const selected = rows.find(p => p.id === selectedId);
  const maintainers = rows.filter(p => p.maintainer);
  async function update(p, enabled) {
    setBusy(p.id);
    try {
      await api.maintainer({ userId: p.id, team: p.role, enabled });
      toast.success('Employee catalog settings updated.'); await load();
    } catch(e) { toast.error(e.message); } finally { setBusy(''); }
  }
  if (error) return <ErrorState message={error} onRetry={load} />;
  return <Card className="p-4 space-y-3">
    <div><h2 className="font-semibold text-ink-900">Employee catalog access</h2><p className="text-sm text-ink-400">Search by name or email to see who can edit catalog apps and manage their access.</p></div>
    <div className="relative">
      <input aria-label="Search registered employees" className={`${INPUT} pr-10`} placeholder="Type a name or registered email to search" value={query} onChange={e => setQuery(e.target.value)} />
      {query && <button type="button" aria-label="Clear employee search" title="Clear search" onClick={() => setQuery('')}
        className="absolute right-3 top-1/2 -translate-y-1/2 rounded px-1 text-lg leading-none text-ink-400 hover:bg-ink-100 hover:text-ink-700">×</button>}
    </div>
    {loading && <p className="text-sm text-ink-400">Loading employees…</p>}
    {!loading && searchTerm.length < 2 && <p className="text-sm text-ink-400">Enter at least two characters to find an active registered employee.</p>}
    {!loading && searchTerm.length >= 2 && !matches.length && <p className="text-sm text-ink-400">No registered team member matches that search.</p>}
    {!!matches.length && <div className="max-h-56 overflow-y-auto divide-y divide-ink-100 border border-ink-100 rounded-lg">
      {matches.map(p => <button type="button" key={p.id} onClick={() => { setSelectedId(p.id); setQuery(p.email); }}
        className={`w-full text-left px-3 py-2 ${selectedId === p.id ? 'bg-brand-50' : 'hover:bg-ink-50'}`}>
        <span className="block text-sm font-medium text-ink-900">{p.name} · {p.role}</span>
        <span className="block text-xs text-ink-500 break-all">{p.email}{p.maintainer ? ' · Can edit catalog apps' : ''}</span>
      </button>)}
    </div>}
    {selected && <div className="pt-3 border-t border-ink-100">
      {teams.includes(selected.role) || selected.maintainer
        ? <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0"><p className="font-semibold text-sm text-ink-900">{selected.name}</p><p className="text-xs text-ink-500 break-all">{selected.email} · {selected.role}</p></div>
          {!selected.maintainer && <Button size="sm" className="shrink-0 self-start sm:self-auto" variant="subtle" disabled={!!busy || !selected.active} onClick={() => update(selected, true)}>Grant app-edit access</Button>}
        </div>
        : <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between"><div className="min-w-0"><p className="font-semibold text-sm text-ink-900">{selected.name}</p><p className="text-xs text-ink-500 break-all">{selected.email} · {selected.role}</p></div><p className="text-sm text-ink-500">{selected.maintainer ? 'Legacy catalog access is enabled.' : 'This account is not part of a catalog team.'}</p></div>}
      {teams.includes(selected.role) && <p className="mt-2 text-xs text-ink-500">{selected.maintainer ? 'Can edit links and app versions for their team.' : 'Can view apps but cannot edit them.'}</p>}
    </div>}
    <div className="border-t border-ink-100 pt-3">
      <h3 className="text-sm font-semibold text-ink-900">People with catalog edit access ({maintainers.length})</h3>
      {maintainers.length
        ? <ul className="mt-2 divide-y divide-ink-100 rounded-lg border border-ink-100">
          {maintainers.map(p => <li key={p.id} className="flex items-center justify-between gap-3 px-3 py-2">
            <button type="button" className="min-w-0 flex-1 text-left hover:text-brand-700" onClick={() => { setSelectedId(p.id); setQuery(p.email); }}>
              <span className="block truncate text-sm font-medium">{p.name} · {p.role}</span>
              <span className="block break-all text-xs text-ink-500">{p.email}</span>
            </button>
            <Button size="sm" variant="secondary" className="shrink-0" disabled={!!busy} onClick={() => update(p, false)}>Remove access</Button>
          </li>)}
        </ul>
        : <p className="mt-1 text-sm text-ink-500">{loading ? 'Loading access list…' : 'No one currently has catalog edit access.'}</p>}
    </div>
  </Card>;
}
export default function SoftwareCatalog() {
  const toast = useToast();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('mine');
  const [query, setQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [teamFilter, setTeamFilter] = useState('');
  const [modal, setModal] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const load = useCallback(async () => {
    setRefreshing(true); setError('');
    try { setData(await api.list()); } catch(e) { setError(e.message); } finally { setRefreshing(false); }
  }, []);
  useEffect(() => { load(); }, [load]);
  if (error && !data) return <ErrorState message={error} onRetry={load} />;
  if (!data) return <p className="text-sm text-ink-400 p-6">Loading software catalog…</p>;
  const canManage = !!data.editorTeams.length;
  const assigned = data.tools.filter(t => t.requirement);
  const manage = tab === 'manage' && canManage;
  const browsingAll = tab === 'all';
  const categories = [...new Set(data.tools.map(t => t.category).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const showCategoryFilter = categories.length > 0;
  const showTeamFilter = manage || browsingAll;
  const baseTools = manage ? data.tools.filter(t => t.canEdit) : browsingAll ? data.tools : assigned;
  const shown = baseTools.filter(t =>
    [t.name,t.category,t.description,t.ownerTeam].join(' ').toLowerCase().includes(query.toLowerCase()) &&
    (!categoryFilter || t.category === categoryFilter) &&
    (!(manage || browsingAll) || !teamFilter || t.ownerTeam === teamFilter || (t.audienceTeams || []).includes(teamFilter)) &&
    (manage || t.versions.some(v => v.os === 'WINDOWS' || v.os === 'ANY')));
  const saveDone = (close = true) => { if (close) setModal(null); load(); };
  async function archive() {
    setArchiving(true);
    try { await api.archive(modal.tool.id); toast.success('Software archived.'); saveDone(); }
    catch(e) { toast.error(e.message); } finally { setArchiving(false); }
  }
  return <div className="space-y-5 pt-3 animate-fade-in">
    <header className="flex flex-wrap items-center justify-between gap-4 rounded-xl bg-white/10 p-4 sm:p-5">
      <div><h1 className="text-2xl font-bold text-ink-900">Software Catalog</h1><p className="text-sm text-ink-500 mt-1">Your team’s approved Windows apps, downloads and setup guides.</p><p className="text-xs text-ink-400 mt-1">{data.role}</p></div>
      <div className="flex shrink-0 gap-2"><Button variant="secondary" loading={refreshing} onClick={load}>Refresh</Button>{manage && <Button onClick={() => setModal({ type:'tool' })}>+ Add software</Button>}</div>
    </header>
    <div className="flex gap-2 flex-wrap border-b border-ink-200 pb-2">
      {[[ 'mine','My software' ],[ 'all','All software' ], ...(canManage ? [['manage','Manage catalog']] : []), ...(data.isAdmin ? [['people','Catalog access']] : [])].map(([id,label]) =>
        <Button key={id} variant={tab === id ? 'primary' : 'ghost'} onClick={() => { setTab(id); setTeamFilter(''); setCategoryFilter(''); setQuery(''); }}>{label}</Button>)}
    </div>
    {error && <p role="alert" className="bg-red-50 rounded-lg text-red-700 text-sm p-3">{error}</p>}
    {tab === 'people' && data.isAdmin ? <People teams={data.teams} /> : <>
      {manage && <p className="text-sm text-ink-500">You can maintain software owned by {data.editorTeams.join(', ')}. Archive tools only when they should no longer appear in the catalog.</p>}
      <div className="space-y-3">
        <input aria-label="Search software" className={INPUT} placeholder={showCategoryFilter ? 'Search software, categories or teams' : 'Search software or teams'} value={query} onChange={e=>setQuery(e.target.value)} />
        {(showCategoryFilter || showTeamFilter) && (
          <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
            {showCategoryFilter && (
              <div className="min-w-0 flex-1">
                <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-400">Categories</p>
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by software category">
                  {['', ...categories].map(category => (
                    <button key={category || 'all'} type="button" aria-pressed={categoryFilter === category}
                      title={category || 'All categories'}
                      onClick={() => setCategoryFilter(category)}
                      className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                        categoryFilter === category
                          ? 'border-brand-500 bg-brand-500 text-white'
                          : 'border-ink-200 bg-white text-ink-600 hover:bg-ink-50'
                      }`}>
                      {category || 'All categories'}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {showTeamFilter && (
              <div className="md:max-w-[48%] md:text-right">
                <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-400">Teams</p>
                <div className="flex flex-wrap gap-1.5 md:justify-end" role="group" aria-label="Filter by team">
                  {['', ...data.teams].map(team => (
                    <button key={team || 'all'} type="button" aria-pressed={teamFilter === team}
                      onClick={() => setTeamFilter(team)}
                      className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                        teamFilter === team
                          ? 'border-brand-500 bg-brand-500 text-white'
                          : 'border-ink-200 bg-white text-ink-600 hover:bg-ink-50'
                      }`}>
                      {team || 'All teams'}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      {shown.length ? <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">{shown.map(t => <ToolCard key={t.id} tool={t} manage={manage} reload={load}
        onEdit={tool=>setModal({type:'tool',tool})} onVersion={(tool,version)=>setModal({type:'version',tool,version})}
        onAssign={tool=>setModal({type:'assign',tool})} onArchive={tool=>setModal({type:'archive',tool})}
        onGuide={(tool,version)=>setModal({type:'guide',tool,version})} onDetails={tool=>setModal({type:'details',tool})} />)}</div>
        : <Card className="p-6"><EmptyState title={manage
          ? 'No software in this view'
          : browsingAll && !baseTools.length
            ? 'No software has been added to the catalog yet'
            : browsingAll
              ? 'No software matches your search or filters'
              : 'No assigned software matches'} />{manage && <div className="text-center"><Button onClick={()=>setModal({type:'tool'})}>Add software</Button></div>}</Card>}
    </>}
    {modal?.type==='tool' && <ToolForm tool={modal.tool} data={data} onClose={()=>setModal(null)} onSaved={saveDone}
      onAddVersion={tool=>setModal({type:'version',tool,version:null})}/>}
    {modal?.type==='version' && <VersionForm tool={modal.tool} version={modal.version} data={data} onClose={()=>setModal(null)} onSaved={saveDone}/>}
    {modal?.type==='assign' && <Assignments tool={modal.tool} data={data} onClose={()=>setModal(null)} onSaved={saveDone}/>}
    {modal?.type==='details' && <ToolDetails tool={modal.tool} reload={load} onClose={()=>setModal(null)}
      onGuide={(tool,version)=>setModal({type:'guide',tool,version})}/>}
    {modal?.type==='guide' && <GuideModal tool={modal.tool} version={modal.version} onClose={()=>setModal(null)}/>}
    {modal?.type==='archive' && <Modal open title="Archive software?" onClose={()=>!archiving&&setModal(null)} footer={<><Button variant="secondary" disabled={archiving} onClick={()=>setModal(null)}>Cancel</Button><Button variant="danger" loading={archiving} onClick={archive}>Archive</Button></>}><p className="text-sm text-ink-600">Archive {modal.tool.name}? It will disappear from everyone’s catalog, but the version history and audit records remain.</p></Modal>}
  </div>;
}

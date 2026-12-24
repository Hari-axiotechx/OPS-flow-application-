import { sha256 } from '@noble/hashes/sha256';

// Catalog uses the existing /api action contract, but never sends the session token in a URL.
const API_URL = import.meta.env.VITE_API_URL || '';
async function request(action, payload = {}, read = false) {
  if (!API_URL) throw new Error('VITE_API_URL is not configured.');
  const token = localStorage.getItem('opsflow_token') || '';
  const headers = { Authorization: `Bearer ${token}` };
  const url = read ? `${API_URL}?${new URLSearchParams({ action })}` : API_URL;
  const response = await fetch(url, read ? { headers, cache: 'no-store' } : {
    method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' },
    cache: 'no-store', body: JSON.stringify({ ...payload, action })
  });
  let data;
  try { data = await response.json(); } catch { throw new Error('Catalog server returned an unexpected response.'); }
  if (!data.ok) throw new Error(data.error || 'Catalog request failed.');
  return data.data;
}

export const GUIDE_ACCEPT = '.pdf,.doc,.docx,.txt,.md,.rtf,.odt,.xls,.xlsx,.ppt,.pptx,.csv,.png,.jpg,.jpeg,.webp';
export const INSTALLER_ACCEPT = '.zip,.jar,.msi,.exe,.tar,.gz,.tgz,.7z,.whl';

async function upload(file, team, kind, onProgress = () => {}) {
  const maxMiB = kind === 'GUIDE' ? 3 : 1024;
  const max = maxMiB * 1024 * 1024;
  if (!file.size || file.size > max) {
    throw new Error(`File must be under ${maxMiB === 1024 ? '1 GiB' : `${maxMiB} MiB`}.`);
  }
  const hash = sha256.create();
  const chunkSize = 8 * 1024 * 1024;
  for (let offset = 0; offset < file.size; offset += chunkSize) {
    const chunk = await file.slice(offset, Math.min(offset + chunkSize, file.size)).arrayBuffer();
    hash.update(new Uint8Array(chunk));
    onProgress({
      fileName: file.name,
      phase: 'Preparing secure upload',
      percent: Math.floor(Math.min(offset + chunk.byteLength, file.size) / file.size * 100),
    });
  }
  const checksumSha256 = Array.from(hash.digest(), x => x.toString(16).padStart(2, '0')).join('');
  const ticket = await request('catalogPrepareUpload', { team, kind, fileName: file.name, size: file.size, checksumSha256 });
  const form = new FormData();
  Object.entries(ticket.fields).forEach(([k, v]) => form.append(k, v));
  form.append('file', file); // S3 requires the file field last.
  onProgress({ fileName: file.name, phase: 'Uploading to S3', percent: 0 });
  await new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', ticket.url);
    xhr.upload.addEventListener('progress', event => {
      if (event.lengthComputable) {
        onProgress({ fileName: file.name, phase: 'Uploading to S3', percent: Math.floor(event.loaded / event.total * 100) });
      }
    });
    xhr.addEventListener('load', () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(`S3 rejected the upload (HTTP ${xhr.status}). Check the bucket region, upload policy, and presigned POST fields.`));
    });
    xhr.addEventListener('error', () => reject(new Error('The S3 upload could not be confirmed by this browser. Check the bucket CORS rule allows POST from this site, then try again.')));
    xhr.addEventListener('abort', () => reject(new Error('The S3 upload was cancelled. Please try again.')));
    xhr.send(form);
  });
  return ticket.ticket;
}

export const catalogService = {
  list: () => request('listCatalog', {}, true),
  people: () => request('catalogAdminPeople', {}, true),
  saveTool: fields => request('catalogSaveTool', fields),
  saveVersion: fields => request('catalogSaveVersion', fields),
  archive: id => request('catalogArchiveTool', { id }),
  assignment: fields => request('catalogSaveAssignment', fields),
  maintainer: fields => request('catalogSetMaintainer', fields),
  level: fields => request('catalogSetLevel', fields),
  status: fields => request('catalogSetStatus', fields),
  download: fields => request('catalogDownload', fields),
  upload
};

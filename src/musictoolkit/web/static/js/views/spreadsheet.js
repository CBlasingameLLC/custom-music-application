// Library spreadsheet: the albums, the songs and the artists of the library as an Excel workbook or as CSV files, for keeping track of what there is. A download is made when it is asked for.
import { api, fmt, html, useAsync, useState, useStore } from '../lib.js';
import { Icon } from '../icons.js';
import { Empty, PageHeader, Spinner } from '../components.js';
import { library } from '../state.js';
import { downloadUrl, fileLabel, introLine, noAudioLine, sheetLine } from '../spreadsheetrows.js';

function Download({ file, name, where, primary }) {
  return html`<a class="btn ${primary ? 'primary' : ''}" href=${downloadUrl(file, where)} download>
    <${Icon} name="download" size=${17} /><span>${fileLabel(file, name)}</span>
  </a>`;
}

export function SpreadsheetView() {
  const rev = useStore(library, (s) => s.rev);
  const [where, setWhere] = useState(true);
  const { data: info, error } = useAsync(() => api('/tools/spreadsheet/info', { params: { where } }), [rev, where]);

  if (error) return html`<${PageHeader} title="Library spreadsheet" /><p class="subtle">${error.message}</p>`;
  if (!info) return html`<${PageHeader} title="Library spreadsheet" /><${Spinner} />`;

  const none = info.songs === 0;
  return html`
    <${PageHeader} title="Library spreadsheet" subtitle="Every album, song and artist you have, as an Excel workbook or as CSV files, to keep track of what you own. It is made from the library as it is now, and nothing in the library is changed." />
    <div class="stat-row">
      <div class="stat"><strong>${fmt.number(info.songs)}</strong><span>${info.songs === 1 ? 'song' : 'songs'}</span></div>
      <div class="stat"><strong>${fmt.number(info.albums)}</strong><span>${info.albums === 1 ? 'album' : 'albums'}</span></div>
      <div class="stat"><strong>${fmt.number(info.artists)}</strong><span>${info.artists === 1 ? 'artist' : 'artists'}</span></div>
    </div>
    <p class="fix-look">${introLine(info)}</p>
    ${none
      ? html`<${Empty} icon="folder" title="Nothing to put in a spreadsheet yet"><p>${introLine(info)} Add the folder your music lives in first.</p><//>`
      : html`
        <label class="check export-where"><input type="checkbox" checked=${where} onChange=${(event) => setWhere(event.target.checked)} /> Say where each file is (its folder, and the name of the file)</label>
        <div class="export-downloads">
          <${Download} file="workbook" where=${where} primary=${true} />
          ${info.sheets.map((sheet) => html`<${Download} key=${sheet.file} file=${sheet.file} name=${sheet.name} where=${where} />`)}
        </div>
        <h2 class="section-title">What is in it</h2>
        <ul class="export-list" aria-label="The tables">
          ${info.sheets.map((sheet) => html`<li key=${sheet.file}><strong>${sheet.name}</strong> <span class="subtle">· ${sheetLine(sheet)}</span></li>`)}
        </ul>
        ${noAudioLine(info.without_audio) && html`<p class="subtle">${noAudioLine(info.without_audio)}</p>`}`}
    <p class="hint-card subtle"><${Icon} name="info" size=${14} /><span>The workbook opens in Excel, Numbers, Google Sheets and LibreOffice: a sheet each for the albums (first), the songs and the artists, with the first row kept on the screen and a filter on every column. The CSV files are the same tables for a program that wants plain text. On a phone it downloads like any file.</span></p>`;
}

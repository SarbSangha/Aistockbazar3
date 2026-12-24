import { useState } from 'react';
import { adminApi } from '../../api';
import Icon from './AdminIcon';
import { ErrorNote, Modal, Select, TempPassword, fmtDateTime, useLoad } from './ui';

const ROLE_HELP = {
  owner: 'Everything: plans, customers, payments, the team and the catalogue.',
  contributor: 'Uploads and edits images only.',
};

export default function TeamPanel({ notify }) {
  const { data, error, reload, setData } = useLoad(() => adminApi.team(), []);
  const [adding, setAdding] = useState(false);
  const [temp, setTemp] = useState(null);
  const [err, setErr] = useState('');

  const change = async (m, body, text) => {
    setErr('');
    try { setData(await adminApi.updateStaff(m.id, body)); notify(text); } catch (x) { setErr(x.message); }
  };
  const reset = async (m) => {
    setErr('');
    try { setTemp({ email: m.email, password: (await adminApi.resetStaffPassword(m.id)).temporary_password }); } catch (x) { setErr(x.message); }
  };

  return (
    <div className="col g16">
      <div className="row between g8">
        <p className="t-sm muted">Each person signs in with their own email. {ROLE_HELP.owner.split(':')[0]}: owners. {ROLE_HELP.contributor}</p>
        <button type="button" className="btn btn-primary" onClick={() => setAdding(true)}><Icon name="plus" />Add person</button>
      </div>
      <ErrorNote text={error || err} />
      {temp && <TempPassword email={temp.email} password={temp.password} onDone={() => setTemp(null)} />}
      {data && (
        <div className="admin-card lib-list">
          {data.map((m) => (
            <div className="lib-row" key={m.id}>
              <span className="avatar">{(m.name || m.email)[0].toUpperCase()}</span>
              <div className="grow">
                <p className="medium lib-title">{m.name || m.email}{m.you ? ' (you)' : ''}</p>
                <p className="t-meta">{m.email} · last sign-in {fmtDateTime(m.last_login_at)}</p>
              </div>
              {m.status === 'disabled' && <span className="badge b-danger">Disabled</span>}
              <div style={{ width: 160 }}>
                <Select value={m.role} disabled={m.you} onChange={(role) => change(m, { role }, `${m.email} is now ${role === 'owner' ? 'an owner' : 'a contributor'}`)}>
                  <option value="owner">Owner</option><option value="contributor">Contributor</option>
                </Select>
              </div>
              {!m.you && (
                <div className="row g4 lib-actions">
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => reset(m)}>Reset password</button>
                  {m.status === 'active'
                    ? <button type="button" className="btn btn-sm btn-ghost" onClick={() => change(m, { status: 'disabled' }, `${m.email} can no longer sign in`)}>Disable</button>
                    : <button type="button" className="btn btn-sm btn-ghost" onClick={() => change(m, { status: 'active' }, `${m.email} can sign in again`)}>Enable</button>}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {adding && <AddStaff onClose={() => setAdding(false)} onAdded={() => { reload(); notify('Added to the team'); }} />}
    </div>
  );
}

function AddStaff({ onClose, onAdded }) {
  const [form, setForm] = useState({ email: '', name: '', role: 'contributor' });
  const [err, setErr] = useState('');
  const [made, setMade] = useState(null);
  const submit = async (e) => {
    e.preventDefault(); setErr('');
    try { setMade(await adminApi.addStaff(form)); onAdded(); } catch (x) { setErr(x.message); }
  };
  return (
    <Modal title="Add a team member" onClose={onClose}>
      {made ? <TempPassword email={made.member.email} password={made.temporary_password} onDone={onClose} /> : (
        <form className="col g12" onSubmit={submit}>
          <div className="field"><label className="t-label" htmlFor="st-email">Email</label>
            <input id="st-email" className="input" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            <p className="help">Use a work email that isn’t a customer account.</p></div>
          <div className="field"><label className="t-label" htmlFor="st-name">Name</label>
            <input id="st-name" className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
          <div className="field"><label className="t-label" htmlFor="st-role">Role</label>
            <Select id="st-role" value={form.role} onChange={(role) => setForm({ ...form, role })}>
              <option value="contributor">Contributor</option><option value="owner">Owner</option>
            </Select>
            <p className="help">{ROLE_HELP[form.role]}</p></div>
          <ErrorNote text={err} />
          <button type="submit" className="btn btn-primary" style={{ alignSelf: 'flex-end' }}>Add and create password</button>
        </form>
      )}
    </Modal>
  );
}

$("#navHosting").onclick = () => location.assign("/api/hosting/page");
const beforeHostingAdmin = $("#navAdmin").onclick;
$("#navAdmin").onclick = async () => {
  await beforeHostingAdmin();
  if (me.role !== "admin" || !$("#settingsForm")) return;
  const panel = document.createElement("section");
  panel.className = "panel";
  panel.innerHTML = `<h2>Hosting Service Charges Permissions</h2>
 <p>View allows reading charges and adding remarks. Upload allows importing and replacing CSV bills. Delete allows deleting and restoring individual months and reading the audit log. Requires View. Changes apply on the next request. Reload the portal to refresh the menu.</p>
 <input type="search" placeholder="Find user or email" aria-label="Find hosting user">
 <div class="tablewrap" style="max-height:330px;overflow:auto"><table><thead><tr><th>User</th><th>View charges</th><th>Upload CSV</th><th>Delete / Restore</th><th></th></tr></thead><tbody></tbody></table></div>`;
  $("#otherView").prepend(panel);
  try {
    const accounts = await api("/hosting/access");
    for (const a of accounts) {
      const row = panel.querySelector("tbody").insertRow();
      row.insertCell().textContent = a.name + " · " + a.email;
      function toggle(key) {
        const input = document.createElement("input");
        input.type = "checkbox";
        input.style.width = "auto";
        input.checked = a[key];
        input.setAttribute("aria-label", a.email + " " + key);
        input.onchange = () => (save.disabled = false);
        row.insertCell().append(input);
        return input;
      }
      const view = toggle("view"),
        upload = toggle("upload"),
        remove = toggle("delete"),
        save = document.createElement("button");
      view.onchange = () => {
        if (!view.checked) remove.checked = false;
        save.disabled = false;
      };
      remove.onchange = () => {
        if (remove.checked) view.checked = true;
        save.disabled = false;
      };
      save.textContent = "Save";
      save.disabled = true;
      row.insertCell().append(save);
      save.onclick = async () => {
        save.disabled = view.disabled = upload.disabled = remove.disabled = true;
        try {
          const result = await api("/hosting/access/" + a.id, {
            view: view.checked,
            upload: upload.checked,
            delete: remove.checked,
          });
          if (a.id === me.id)
            $("#navHosting").hidden = !(result.view || result.upload);
          toast("Hosting permissions saved");
        } catch (e) {
          save.disabled = false;
          toast(e.message);
        } finally {
          view.disabled = upload.disabled = remove.disabled = false;
        }
      };
    }
    panel.querySelector("[type=search]").oninput = (e) => {
      for (const row of panel.querySelectorAll("tbody tr"))
        row.hidden = !row.cells[0].textContent
          .toLowerCase()
          .includes(e.target.value.trim().toLowerCase());
    };
  } catch (e) {
    panel.textContent = e.message;
  }
};

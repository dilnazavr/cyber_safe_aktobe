/* Region -> district -> school cascade and a quick check before sending.
   The server validates everything again. */
(function () {
  "use strict";
  const form = document.getElementById("regForm");
  if (!form) return;
  const region = document.getElementById("region_id");
  const district = document.getElementById("district_id");
  const school = document.getElementById("school_id");

  function filter(select, parentValue) {
    let keep = false;
    select.querySelectorAll("option[data-parent]").forEach((o) => {
      const show = !!parentValue && o.dataset.parent === parentValue;
      o.hidden = !show;
      o.disabled = !show;
      if (show && o.selected) keep = true;
    });
    if (!keep) select.value = "";
  }
  function update() {
    filter(district, region.value);
    filter(school, district.value);
  }
  region.addEventListener("change", update);
  district.addEventListener("change", () => filter(school, district.value));
  // Only one region (Aktobe oblast) in the directory: pick it for the student.
  if (!region.value && region.options.length === 2) region.selectedIndex = 1;
  update();

  form.addEventListener("submit", (ev) => {
    let ok = true;
    form.querySelectorAll("[required]").forEach((el) => {
      const bad = el.type === "checkbox" ? !el.checked : !el.value.trim();
      el.classList.toggle("is-invalid", bad);
      if (bad) ok = false;
    });
    if (!ok) ev.preventDefault();
  });
})();

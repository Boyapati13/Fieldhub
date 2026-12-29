import { patch } from "@web/core/utils/patch";
import { NavBar } from "@web/webclient/navbar/navbar";

const icons = {
    project: "account_tree", stock: "inventory_2", purchase: "shopping_cart", crm: "group",
    mail: "mail", calendar: "calendar_today", hr_timesheet: "schedule", hr: "badge",
    website: "public", account: "payments", repair: "settings", fleet: "local_shipping",
    mrp: "factory", sale: "sell", sale_management:"sell", maintenance: "settings", base: "tune",
    hr_recruitment: "person_add", survey: "checklist", website_slides: "article",
    contacts: "person", hr_expense: "payments", hr_attendance: "schedule",
    hr_holidays: "calendar_today", spreadsheet_dashboard: "bar_chart", project_todo: "check",
};
// Apps used to run jobs come first; everything else follows.
const siteApps = ["fieldhub_operations", "project", "hr_timesheet", "stock", "purchase", "mail", "calendar"];
patch(NavBar.prototype, {
    get fhGroups() {
        const rank = (app) => siteApps.indexOf((app.xmlid || "").split(".")[0]);
        const site = this.fhApps.filter((app) => rank(app) >= 0).sort((a, b) => rank(a) - rank(b));
        const rest = this.fhApps.filter((app) => rank(app) < 0);
        return [{ title: "Site and projects", apps: site }, { title: "Business", apps: rest }].filter((g) => g.apps.length);
    },
    get fhApps() {
        const query = (this.state.fhQuery || "").trim().toLocaleLowerCase();
        return this.menuService.getApps().filter(app => app.name.toLocaleLowerCase().includes(query));
    },
    fhIcon(app) {
        return icons[(app.xmlid || "").split(".")[0]] || "apps";
    },
    toggleRail() {
        this.state.fhQuery = "";
        this.state.fhCompact = !this.state.fhCompact;
    },
    fhSelect(app) {
        if (app && this._isAvailable(app)) {
            this.state.fhQuery = "";
            this.onNavBarDropdownItemSelection(app);
        }
    },
});

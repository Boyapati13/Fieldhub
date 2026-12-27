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
patch(NavBar.prototype, {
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

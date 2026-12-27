import { patch } from "@web/core/utils/patch";
import { NavBar } from "@web/webclient/navbar/navbar";

const icons = {
    project: "building-o", stock: "cubes", purchase: "shopping-cart", crm: "handshake-o",
    mail: "comments-o", calendar: "calendar", hr_timesheet: "clock-o", hr: "users",
    website: "globe", account: "calculator", repair: "wrench", fleet: "truck",
    mrp: "industry", sale: "line-chart", maintenance: "cog", base: "sliders",
    hr_recruitment: "user-plus", survey: "check-square-o", website_slides: "graduation-cap",
    contacts: "address-book-o", hr_expense: "credit-card", hr_attendance: "id-badge",
    hr_holidays: "plane", spreadsheet_dashboard: "bar-chart", project_todo: "check",
};

patch(NavBar.prototype, {
    get fhApps() {
        const query = (this.state.fhQuery || "").trim().toLocaleLowerCase();
        return this.menuService.getApps().filter(app => app.name.toLocaleLowerCase().includes(query));
    },
    fhIcon(app) {
        return "fa fa-" + (icons[(app.xmlid || "").split(".")[0]] || "th-large");
    },
    fhSelect(app) {
        if (app && this._isAvailable(app)) {
            this.state.fhQuery = "";
            this.onNavBarDropdownItemSelection(app);
        }
    },
});

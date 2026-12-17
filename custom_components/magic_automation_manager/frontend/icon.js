// A single 24 x 24 outline. Home Assistant supplies the current theme color.
const path = "M 7.8 9.3 C 4.5 5.7 4.1 1.8 6.5 1 C 9 0.2 11.1 4.4 11.8 8.9 L 10 9 C 9.3 5.5 7.9 2.6 7 2.7 C 6.1 3 7.4 6.6 9.9 9 Z M 12.1 9 C 12.8 4.6 16 0.1 18.5 1.6 C 20.8 3 19.1 6.7 16.2 9.4 L 14 9 C 16.6 6.5 18.6 3.8 17.6 3.1 C 16.6 2.5 14.5 5.9 13.9 9.1 Z M 1 11.6 C 1 7.4 23 7.4 23 11.6 C 23 12.8 21.6 13.6 19.8 14.1 L 18.5 21 C 18.1 23.7 5.9 23.7 5.5 21 L 4.2 14.1 C 2.4 13.6 1 12.8 1 11.6 Z M 2.9 11.6 C 5 13.5 19 13.5 21.1 11.6 C 19 9.8 5 9.8 2.9 11.6 Z M 6.1 14.5 L 6.4 16.2 C 9.9 17 14.1 17 17.6 16.2 L 17.9 14.5 C 14 15.1 10 15.1 6.1 14.5 Z M 6.8 18 L 7.3 20.5 C 8.7 21.4 15.3 21.4 16.7 20.5 L 17.2 18 C 13.9 18.7 10.1 18.7 6.8 18 Z";
const icons = window.customIcons ??= {};
icons["magic-automation-manager"] ??= {
  async getIcon(name) {
    return name === "hat" ? { path } : undefined;
  },
  async getIconList() {
    return [{ name: "hat" }];
  },
};

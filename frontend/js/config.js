function changepass_alert(string) {
    const msglabel = document.getElementById("passchange_msg_label");
    msglabel.textContent = string;
    msglabel.classList.add("alert");
}

function changepass_info(string) {
    const msglabel = document.getElementById("passchange_msg_label");
    msglabel.textContent = string;
    msglabel.classList.remove("alert");
}

function changepass() {
    const curpass_field = document.getElementById("old_pass_input");
    const newpass_field = document.getElementById("new_pass_input");
    const confirmpass_field = document.getElementById("confirm_pass_input");
    const confirm_button = document.getElementById("changepass_btn");

    if (curpass_field.value == "" || newpass_field == "") return;
    
    if (newpass_field.value != confirmpass_field.value) {
        changepass_alert(confirm_button.dataset.labelPasswdNotMatch);
        newpass_field.classList.add("alerted");
        confirmpass_field.classList.add("alerted");
        return;
    }

    changepass_info(document.getElementById("passchange_msg_label").dataset.labelProcessing);

    let failed = false;
    fetch("/api/changepass", {
        method: 'GET',
        headers: {
            'Content-Type': 'application/json',
            'cpass': curpass_field.value,
            'npass': newpass_field.value
        }
    }).then(response => {
        if (response.status != 200) failed = true;
        return response.text();
    }).then(data => {
        if (failed) {
            curpass_field.classList.add("alerted");
            changepass_alert(data);
        } else {
            curpass_field.classList.remove("alerted");
            changepass_info(data);
        }
    });
}

// helper function for fetchdetails
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function fetchdetails() {
    const realname_field = document.getElementById("realname");
    const bio_field = document.getElementById("bio");
    const gender_field = document.getElementById("gender");
    const birthday_field = document.getElementById("birthday");

    let ok = false;

    let tries = 0;
    while (true) {
        tries++;

        try {
            const response = await fetch("/api/getuserdata", {
                credentials: 'same-origin',
            });

            if (!response.ok) {
                console.error(`At ${tries} retries, HTTP ${response.status}`);
            } else {
                const data = await response.json();

                // console.log(data);
                realname_field.value = data["realname"];
                realname_field.disabled = false;

                bio_field.value = data["bio"];
                bio_field.disabled = false;

                gender_field.selectedIndex = Number(data["gender"]);
                gender_field.disabled = false;

                if (data["birthday"]) birthday_field.value = new Date(data["birthday"] * 1000).toISOString().slice(0, 10);
                birthday_field.disabled = false;

                break;
            }
        } catch (error) {
            console.error(`At ${tries} retries, ${error.message}`);
        }

        await sleep(500);
    }
}

async function updatedetails() {
    const realname_field = document.getElementById("realname");
    const bio_field = document.getElementById("bio");
    const gender_field = document.getElementById("gender");
    const birthday_field = document.getElementById("birthday");

    const changedetails_label = document.getElementById("detailschange_msg_label");
    changedetails_label.textContent = changedetails_label.dataset.labelProcessing;

    try {
        const response = await fetch('/api/updatedetails', {
            credentials: 'same-origin',
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                "realname": realname_field.value,
                "bio": bio_field.value,
                "gender": (gender_field.selectedIndex ? "F" : "M"),
                "birthday": (Number.isNaN(birthday_field.valueAsNumber) ? null : Math.floor(birthday_field.valueAsNumber / 1000))
            })
        });

        if (!response.ok) {
            changedetails_label.classList.add("alert");
        } else {
            changedetails_label.classList.remove("alert");
        }

        const response_data = await response.text();
        changedetails_label.textContent = response_data;
    } catch (error) {
        changedetails_label.classList.add("alert");
        changedetails_label.textContent = error.message;
    }
}

function updateprofilepic() {
    const input = document.createElement("input");
    input.type = 'file';
    input.accept = 'image/*';

    const pfpsel_img = document.getElementById("profile_pic_selector_img");
    const pfpsel_label = document.getElementById("pfpsel_label");

    input.onchange = async (event) => {
        const file = event.target.files[0];
        if (!file) return;

        try {
            console.log(file);

            const response = await fetch('/api/updateprofilepic', {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': file.type || 'application/octet-stream'
                },
                body: file
            });

            const data = await response.text();
            
            if (response.ok) {
                // console.log(data);
                const url = pfpsel_img.src;

                await fetch(url, { cache: 'reload', mode: 'no-cors' });
                pfpsel_img.src = '';
                pfpsel_img.src = url;

                pfpsel_label.classList.remove("alert");
            } else {
                // console.error(data);
                pfpsel_label.classList.add("alert");
            }

            pfpsel_label.classList.add("shown");
            pfpsel_label.textContent = data;
        } catch (error) {
            // console.error(error);
            pfpsel_label.classList.add("alert");
            pfpsel_label.classList.add("shown");
            pfpsel_label.textContent = data;
        }
    }

    input.click();
}

document.addEventListener("DOMContentLoaded", (e) => {
    document.getElementById("old_pass_input").addEventListener("keypress", (e) => {
        if (e.key == "Enter") document.getElementById("new_pass_input").focus();
    });

    document.getElementById("new_pass_input").addEventListener("keypress", (e) => {
        if (e.key == "Enter") document.getElementById("confirm_pass_input").focus();
    });

    document.getElementById("confirm_pass_input").addEventListener("keypress", (e) => {
        if (e.key == "Enter") changepass();
    });

    const fields = document.querySelectorAll(".config_field");
    const links = document.querySelectorAll(".config_nav a");

    const link_by_id = {};
    links.forEach(link => {
        link_by_id[link.getAttribute("href").slice(1)] = link;
    });

    // observe scroll by intersection?
    const observer = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                links.forEach(l => {
                    l.classList.remove("highlighted");
                });

                link_by_id[entry.target.id]?.classList.add("highlighted");
            }
        });
    }, {
        rootMargin: "-130px 0px -60% 0px", // exclude navbar and most of the screen since thats not needed, we just check the top
        threshold: 0
    });

    fields.forEach(field => observer.observe(field));

    fetchdetails();
});
/// Steam Drop Frontend Application
// Общается с serve.py через JSON API

// DOM Elements
const weekDatesEl = document.getElementById('week-dates');
const daysRemainingEl = document.getElementById('days-remaining');
const itemsEmpty = document.getElementById('items-empty');
const itemsContent = document.getElementById('items-content');
const itemsTableBody = document.getElementById('items-table-body');
const itemForm = document.getElementById('item-form');
const formAction = document.getElementById('form-action');
const newItemName = document.getElementById('new-item-name');
const newQuality = document.getElementById('new-quality');
const newTargetDate = document.getElementById('new-target-date');
const newGoalName = document.getElementById('new-goal-name');
const newPriority = document.getElementById('new-priority');

// API base path (относительные пути, сервер отдаст статику с CSP)
const API_BASE = '/api';

// Инициализация при загрузке
document.addEventListener('DOMContentLoaded', () => {
    loadWeekInfo();
    loadItems();
    formAction.value = 'add';
});

// Загрузка информации о неделе
async function loadWeekInfo() {
    try {
        const res = await fetch(`${API_BASE}/week`);
        const data = await res.json();
        
        if (data.current_week) {
            weekDatesEl.textContent = data.current_week;
        }
        if (data.days_remaining !== undefined) {
            daysRemainingEl.textContent = `Дней до конца недели: ${data.days_remaining}`;
        }
        // Обновляем состояние формы добавления
        if (data.drop_completed) {
            newItemName.disabled = true;
            alert('Текущая неделя завершена, дроп уже выбит!');
        } else {
            newItemName.disabled = false;
        }
    } catch (err) {
        console.error('Ошибка загрузки недели:', err);
    }
}

// Загрузка списка предметов
async function loadItems() {
    try {
        const res = await fetch(`${API_BASE}/items`);
        const items = await res.json();
        
        if (items.length === 0) {
            itemsEmpty.style.display = 'block';
            itemsContent.style.display = 'none';
            return;
        }
        
        itemsEmpty.style.display = 'none';
        itemsContent.style.display = 'block';
        
        itemsTableBody.innerHTML = '';
        
        items.forEach(item => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td>${htmlEscape(item.item_name)}</td>
                <td>${htmlEscape(item.quality || '—')}</td>
                <td>${htmlEscape(item.goal_name || '—')}</td>
                <td>${htmlEscape(item.target_date || '—')}</td>
                <td>
                    <span class="status-${item.status || 'active'}">
                        ${htmlEscape(item.status || 'active')}
                    </span>
                </td>
                <td>
                    <button class="edit-btn" data-id="${item.id}">Ред.</button>
                    <button class="delete-btn" data-id="${item.id}">Уд.</button>
                </td>
            `;
            itemsTableBody.appendChild(tr);
        });
        
        // Attach event listeners
        document.querySelectorAll('.edit-btn').forEach(btn => {
            btn.addEventListener('click', () => editItem(btn.dataset.id));
        });
        document.querySelectorAll('.delete-btn').forEach(btn => {
            btn.addEventListener('click', () => deleteItem(btn.dataset.id));
        });
        
    } catch (err) {
        console.error('Ошибка загрузки предметов:', err);
    }
}

// HTML escape функция
function htmlEscape(text) {
    if (typeof text !== 'string') return String(text);
    return text
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

// Добавить/обновить предмет
itemForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    
    const action = formAction.value;
    const itemData = {
        item_name: newItemName.value.trim(),
        quality: newQuality.value || '',
        target_date: newTargetDate.value.trim() || '',
        goal_name: newGoalName.value.trim() || '',
        priority: parseInt(newPriority.value) || 0
    };
    
    // Валидация
    if (!itemData.item_name) {
        alert('Введите название предмета');
        return;
    }
    
    try {
        let res;
        if (action === 'add') {
            res = await fetch(`${API_BASE}/items`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(itemData)
            });
        } else {
            // Режим редактирования — передаем id через скрытое поле или в данных
            // Для простоты добавим id в данные
            itemData.id = parseInt(formAction.dataset.id || '0');
            res = await fetch(`${API_BASE}/items/${itemData.id}`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(itemData)
            });
        }
        
        const data = await res.json();
        
        if (res.ok) {
            alert(data.status || 'Успешно');
            formAction.value = 'add';
            itemForm.reset();
            loadItems();
            loadWeekInfo();
        } else {
            alert(data.error || 'Ошибка сервера');
        }
    } catch (err) {
        console.error('API error:', err);
        alert('Ошибка связи с сервером');
    }
});

// Редактирование предмета
async function editItem(id) {
    try {
        const res = await fetch(`${API_BASE}/items/${id}`);
        const item = await res.json();
        
        if (!item.id) {
            alert('Предмет не найден');
            return;
        }
        
        formAction.value = 'edit';
        formAction.dataset.id = id;
        
        newItemName.value = item.item_name || '';
        newQuality.value = item.quality || '';
        newTargetDate.value = item.target_date || '';
        newGoalName.value = item.goal_name || '';
        newPriority.value = item.priority || 0;
        
        // Скролл к форме
        itemForm.scrollIntoView({ behavior: 'smooth' });
    } catch (err) {
        console.error('Error fetching item:', err);
        alert('Ошибка загрузки данных');
    }
}

// Удаление предмета
async function deleteItem(id) {
    if (!confirm('Удалить этот предмет из списка?')) return;
    
    try {
        const res = await fetch(`${API_BASE}/items/${id}`, {
            method: 'DELETE'
        });
        const data = await res.json();
        
        if (res.ok) {
            alert(data.status || 'Удалено');
            loadItems();
            loadWeekInfo();
        } else {
            alert(data.error || 'Ошибка');
        }
    } catch (err) {
        console.error('Error deleting item:', err);
        alert('Ошибка связи');
    }
});
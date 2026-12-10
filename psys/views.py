from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404,render,redirect
from django.urls import reverse
from django.views.decorators.http import require_POST
from functools import wraps
from .forms import CustomerSearchForm,LoginForm,CustomerRegistForm
from .models import Customer,Employee,CustomerNumbering

# ログインチェック関数
def employee_auth_required(view_func):
    @wraps(view_func)
    def wrapper(request,*args,**kwargs):
        if not request.session.get("employee_no"):
            return redirect("psys:login")
        return view_func(request,*args,**kwargs)
    return wrapper

def index(request):
    return render(request,"psys/index.html")

@employee_auth_required
def MainMenu(request):
    return render(request,"psys/MainMenu.html")

@employee_auth_required
def CustomerManagementMenu(request):
    return render(request, "psys/CustomerManagementMenu.html")

def login(request):
    # ログイン済ならメインメニューにリダイレクト
    if request.method == "GET" and request.session.get("employee_no"):
        return redirect("psys:main_menu")  # ログイン後に遷移するURL名に変更
    
    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            employee_no = form.cleaned_data['employee_no']
            password = form.cleaned_data['password']

            login_failed = False

            # getで取得すると例外が発生するためfilterで取得、employee_noはPKだがQuerySetから先頭を取得
            employee = Employee.objects.filter(employee_no=employee_no).first()

            if employee:
                if employee.password != password:
                    login_failed = True
                else:
                    # ログイン成功
                    request.session['employee_no'] = employee.employee_no
                    request.session['employee_name'] = employee.employee_name
                    return redirect('psys:main_menu')
            else:
                # ユーザーが存在しない場合もフラグを立てる
                login_failed = True


            if login_failed:
                # PRGパターン: エラー文言をセッションに格納してGETリクエストへ飛ばす
                request.session['login_error'] = "従業員番号、またはパスワードに誤りがあります。"
                return redirect('psys:login')
        else:
            # フォーム自体のバリデーションがFalse
            request.session['login_error'] = "従業員番号、またはパスワードに誤りがあります。"
            return redirect('psys:login')

    else:
        # GETリクエスト時：セッションからエラーメッセージを取り出して1回だけ表示（ポップ）
        form = LoginForm()
        error_message = request.session.pop('login_error', None)

        context = {
            'form': form,
            'error_message': error_message
        }
        return render(request, 'psys/login.html', context)

@employee_auth_required
def CustomerSearch(request):
    customer = None
    error_message = None
    form = CustomerSearchForm()
    if request.method == 'POST':

        # バリデーション
        form = CustomerSearchForm(request.POST)
        if form.is_valid():
            code = form.cleaned_data.get("customer_code")
            #sessionにseartch_idを格納
            request.session["seartch_customer_code"] = code
            #redirect
            return redirect('psys:CustomerSearch')
        # バリデーションエラー
        else:
            errors = form.errors.get('customer_code')
            if errors:
                error_message = errors[0]
    else:
        # セッションから顧客IDを取得
        code = request.session.pop("seartch_customer_code",None)

        if code:
            form = CustomerSearchForm(initial={'customer_code':code})
            try:
                customer = Customer.objects.get(customer_code=code,delete_flag=False)
            except ObjectDoesNotExist:
                error_message = "該当する顧客は登録されていません"

    context = {
        'form':form,
        'customer':customer,
        'error_message':error_message
    }

    return render(request,"psys/CustomerSearch.html",context)

# 確認用簡易ログアウト
def logout(request):
    request.session.flush()
    return redirect("psys:login")

@employee_auth_required
def CustomerRegist(request):
    if request.method == 'POST':
        form = CustomerRegistForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():#トランザクション処理
                    # 採番テーブルから最新番号を取得
                    seq = CustomerNumbering.objects.select_for_update().get()
                    next_num = seq.customer_code + 1
                    next_code = f"RA{next_num:04d}"

                    # 採番テーブルを更新(主キーがないため再検索してアップデート)
                    CustomerNumbering.objects.filter(
                        customer_code=seq.customer_code
                    ).update(customer_code=next_num)

                    # 得意先に追加
                    customer = form.save(commit=False) #得意先を生成(コミットしない)
                    customer.customer_code = next_code #得意先番号を設定
                    customer.delete_flag = 0 #論理削除をFalse
                    customer.discount_rate = 0 #割引率をゼロ
                    customer.save(force_insert=True) #INSERTを強制
                    form.save_m2m() #commit=Falseの解消
                    return redirect('psys:CustomerRegistDone')

            except IntegrityError as e:# DB整合性エラー
                form.add_error(None, f"登録処理でエラーが発生: {e}")
    else:
        form = CustomerRegistForm()
    context = {
        "form":form,
        "title":"登録",
        }
    return render(request,"psys/CustomerRegist.html",context)

# 仕様にはないがPRGパターンのための完了画面
@employee_auth_required
def CustomerRegistDone(request):
    return render(request,'psys/CustomerRegistDone.html')

# 削除処理(確認画面は無し)
@employee_auth_required
@require_POST
def CustomerDelete(request):
    try:
        target_id = request.POST.get("target_id")
        if target_id:
            # 論理削除
            customer = Customer.objects.get(pk=target_id)
            customer.customer_name = None
            customer.customer_telno = None
            customer.customer_address = None
            customer.discount_rate = None
            customer.customer_postalcode = None
            customer.delete_flag = True
            customer.save()
            # 削除しましたページをワンタイムにする
            request.session['customerDeleteToken'] = True
            return redirect('psys:CustomerDeleteResult')
    except ObjectDoesNotExist:
        return HttpResponse("存在しない得意先です")


@employee_auth_required
def CustomerDeleteResult(request):
    # セッションにcustomerDeleteTokenがあれば削除、なければリダイレクト
    if not request.session.pop("customerDeleteToken", False):
        return redirect("psys:CustomerSearch")
    return render(request,"psys/CustomerResult.html",{"title":"削除"})

# 更新処理
@employee_auth_required
def CustomerUpdate(request,pk):
    # オブジェクトを取得
    customer = get_object_or_404(Customer,pk=pk)
    # POST で更新
    if request.method == 'POST':
        form = CustomerRegistForm(request.POST,instance=customer)
        if form.is_valid():
            form.save()
            # 更新しましたページをワンタイムにする
            request.session['customerUpdateToken'] = True
            return redirect('psys:CustomerUpdateResult')
            
    # GET でform表示
    else:
        form = CustomerRegistForm(instance=customer)
        context = {
            "form":form,
            "title":"更新",
        }
    # print("form:", form)
    return render(request,"psys/CustomerRegist.html",context)
    
@employee_auth_required
def CustomerUpdateResult(request):
    # セッションにcustomerDeleteTokenがあれば削除、なければリダイレクト
    if not request.session.pop("customerUpdateToken", False):
        return redirect("psys:CustomerSearch")
    return render(request,"psys/CustomerResult.html",{"title":"更新"})
